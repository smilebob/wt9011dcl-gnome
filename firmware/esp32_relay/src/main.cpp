/*
 * Unidirectional WT9011DCL-BT5.0 BLE -> Wi-Fi SoftAP UDP Relay (ESP32-S3 / ESP32-C3)
 *
 * - Hosts a local WPA2 SoftAP (192.168.4.1) with no internet routing.
 * - Listens for 4-byte PC heartbeats ("WTHB") on UDP port 5555 to learn unicast destination.
 * - Connects via NimBLE to a nearby WitMotion WT9011DCL sensor and subscribes to 0x61 notifications.
 * - Forwards each 20-byte 0x61 frame in a 19-byte packed header + sliding redundancy window (k=1..2
 *   previous frames, oldest-first) so isolated 1-2 packet Wi-Fi drops are recovered without TCP stalls.
 * - Strictly unidirectional: no uplink GATT write control channel in v1.
 */

#include <Arduino.h>
#include <NimBLEDevice.h>
#include <Preferences.h>
#include <WiFi.h>
#include <WiFiUdp.h>
#include <esp_system.h>
#include <esp_timer.h>

#ifndef WT9011_RELEASE_BUILD
#if __has_include("secrets.h")
#include "secrets.h"
#else
#include "secrets.h.example"
#endif
#endif

static constexpr uint16_t UDP_PORT = 5555;
static constexpr uint32_t HEARTBEAT_TIMEOUT_MS = 10000;
static constexpr uint8_t FRAME_LEN = 20;
static constexpr uint8_t REDUNDANCY_WINDOW = 3; // Current + 2 previous frames

static const char* NOTIFY_UUIDS[] = {
    "0000ffe1-0000-1000-8000-00805f9b34fb",
    "0000ffe4-0000-1000-8000-00805f9b34fb",
    "0000fff1-0000-1000-8000-00805f9b34fb",
    "0000ffe9-0000-1000-8000-00805f9b34fb",
};

struct __attribute__((packed)) UdpTelemetryHeader {
    uint8_t magic[2];      // 'W', 'T'
    uint16_t boot_id;      // Random per boot
    uint32_t seq;          // Sequence number of newest frame
    uint64_t esp_ts_us;    // Monotonic esp_timer_get_time()
    int8_t rssi;           // BLE RSSI
    uint8_t frame_count;   // 1..3 (oldest-first)
    uint8_t frame_len;     // 20
};
static_assert(sizeof(UdpTelemetryHeader) == 19, "Header must match Python struct '<2sHIQbBB' (19 bytes)");

static WiFiUDP udp;
static IPAddress peer_ip;
static uint16_t peer_port = UDP_PORT;
static uint32_t last_heartbeat_ms = 0;
static bool peer_known = false;

static uint16_t g_boot_id = 0;
static uint32_t g_seq = 0;
static uint8_t g_ring[REDUNDANCY_WINDOW][FRAME_LEN];
static uint8_t g_ring_filled = 0;
static bool g_unprovisioned = false;

static NimBLEClient* g_client = nullptr;
static NimBLEAdvertisedDevice* g_target_device = nullptr;
static volatile bool g_do_connect = false;
static volatile bool g_ble_connected = false;
static portMUX_TYPE g_ring_mux = portMUX_INITIALIZER_UNLOCKED;

static void send_redundant_udp_frame(const uint8_t* frame20) {
    if (!peer_known) {
        return;
    }

    uint8_t packet[sizeof(UdpTelemetryHeader) + REDUNDANCY_WINDOW * FRAME_LEN];
    UdpTelemetryHeader hdr{};
    uint8_t count = 0;

    portENTER_CRITICAL(&g_ring_mux);
    if (g_ring_filled < REDUNDANCY_WINDOW) {
        memcpy(g_ring[g_ring_filled], frame20, FRAME_LEN);
        g_ring_filled++;
    } else {
        memmove(g_ring[0], g_ring[1], (REDUNDANCY_WINDOW - 1) * FRAME_LEN);
        memcpy(g_ring[REDUNDANCY_WINDOW - 1], frame20, FRAME_LEN);
    }
    count = g_ring_filled;
    uint32_t cur_seq = g_seq++;
    memcpy(packet + sizeof(UdpTelemetryHeader), g_ring[0], count * FRAME_LEN);
    portEXIT_CRITICAL(&g_ring_mux);

    hdr.magic[0] = 'W';
    hdr.magic[1] = 'T';
    hdr.boot_id = g_boot_id;
    hdr.seq = cur_seq;
    hdr.esp_ts_us = static_cast<uint64_t>(esp_timer_get_time());
    hdr.rssi = (g_client && g_ble_connected) ? static_cast<int8_t>(g_client->getRssi()) : -100;
    hdr.frame_count = count;
    hdr.frame_len = FRAME_LEN;
    memcpy(packet, &hdr, sizeof(UdpTelemetryHeader));

    udp.beginPacket(peer_ip, peer_port);
    udp.write(packet, sizeof(UdpTelemetryHeader) + count * FRAME_LEN);
    udp.endPacket();
}

static void on_ble_notify(NimBLERemoteCharacteristic* /*chr*/, uint8_t* data, size_t len, bool /*is_notify*/) {
    size_t offset = 0;
    while (offset + FRAME_LEN <= len) {
        if (data[offset] == 0x55 && data[offset + 1] == 0x61) {
            send_redundant_udp_frame(data + offset);
            offset += FRAME_LEN;
        } else {
            offset += 1;
        }
    }
}

class ClientCallbacks : public NimBLEClientCallbacks {
    void onConnect(NimBLEClient* /*client*/) override {
        g_ble_connected = true;
        Serial.println("[BLE] Connected to WT9011DCL");
    }
    void onDisconnect(NimBLEClient* /*client*/) override {
        g_ble_connected = false;
        Serial.println("[BLE] Disconnected; resuming scan");
    }
};

class ScanCallbacks : public NimBLEAdvertisedDeviceCallbacks {
    void onResult(NimBLEAdvertisedDevice* dev) override {
        std::string name = dev->getName();
        bool match = (name.find("WT901") != std::string::npos) || (name.find("WIT") != std::string::npos);
        if (match) {
            NimBLEDevice::getScan()->stop();
            g_target_device = dev;
            g_do_connect = true;
            Serial.printf("[BLE] Found target: %s\n", name.c_str());
        }
    }
};

static bool connect_to_sensor() {
    if (!g_target_device) {
        return false;
    }
    if (!g_client) {
        g_client = NimBLEDevice::createClient();
        g_client->setClientCallbacks(new ClientCallbacks(), false);
        g_client->setConnectionParams(12, 12, 0, 200);
    }
    if (!g_client->connect(g_target_device)) {
        return false;
    }
    auto* services = g_client->getServices(true);
    if (!services) {
        g_client->disconnect();
        return false;
    }
    for (auto* svc : *services) {
        auto* chars = svc->getCharacteristics(true);
        if (!chars) {
            continue;
        }
        for (auto* chr : *chars) {
            if (!chr->canNotify()) {
                continue;
            }
            std::string uuid = chr->getUUID().toString();
            for (const char* expected : NOTIFY_UUIDS) {
                if (uuid == expected) {
                    if (chr->subscribe(true, on_ble_notify)) {
                        Serial.printf("[BLE] Subscribed to %s\n", uuid.c_str());
                        return true;
                    }
                }
            }
        }
    }
    g_client->disconnect();
    return false;
}

static void poll_udp_heartbeat() {
    int pkt_size = udp.parsePacket();
    if (pkt_size >= 4) {
        uint8_t buf[8];
        int n = udp.read(buf, sizeof(buf));
        if (n >= 4 && memcmp(buf, "WTHB", 4) == 0) {
            peer_ip = udp.remoteIP();
            peer_port = udp.remotePort();
            last_heartbeat_ms = millis();
            udp.beginPacket(peer_ip, peer_port);
            udp.write(reinterpret_cast<const uint8_t*>("WTOK"), 4);
            udp.endPacket();
            if (!peer_known) {
                peer_known = true;
                Serial.printf("[UDP] Registered PC peer %s:%u\n", peer_ip.toString().c_str(), peer_port);
            }
        }
    }
    if (peer_known && (millis() - last_heartbeat_ms) > HEARTBEAT_TIMEOUT_MS) {
        peer_known = false;
        Serial.println("[UDP] PC heartbeat timeout; pausing TX");
    }
}

void setup() {
    Serial.begin(115200);
    g_boot_id = static_cast<uint16_t>(esp_random() & 0xFFFF);

    Preferences prefs;
    String ap_ssid;
    String ap_pass;
    if (prefs.begin("wt9011", true)) {
        ap_ssid = prefs.getString("ssid", "");
        ap_pass = prefs.getString("pass", "");
        prefs.end();
    }

#ifdef WT9011_RELEASE_BUILD
    if (ap_ssid.isEmpty() || ap_pass.length() < 8) {
        g_unprovisioned = true;
        Serial.println("[WiFi] Unprovisioned release firmware (missing NVS 'wt9011' ssid/pass).");
        Serial.println("[WiFi] Run the WT9011DCL Monitor ESP32 setup wizard to provision credentials.");
        return;
    }
#else
    if (ap_ssid.isEmpty() || ap_pass.length() < 8) {
        ap_ssid = WIFI_AP_SSID;
        ap_pass = WIFI_AP_PASS;
    }
#endif

    WiFi.mode(WIFI_AP);
    WiFi.setSleep(false);
    WiFi.softAP(ap_ssid.c_str(), ap_pass.c_str());
    udp.begin(UDP_PORT);
    Serial.printf("[WiFi] SoftAP '%s' ready at %s:%u (boot_id=%u)\n",
                  ap_ssid.c_str(), WiFi.softAPIP().toString().c_str(), UDP_PORT, g_boot_id);

    NimBLEDevice::init("WT9011-Relay");
    NimBLEDevice::setPower(ESP_PWR_LVL_P9);
    auto* scan = NimBLEDevice::getScan();
    scan->setAdvertisedDeviceCallbacks(new ScanCallbacks(), false);
    scan->setInterval(45);
    scan->setWindow(30);
    scan->setActiveScan(true);
    scan->start(0, nullptr, false);
}

void loop() {
    if (g_unprovisioned) {
        delay(1000);
        return;
    }

    poll_udp_heartbeat();

    if (g_do_connect) {
        g_do_connect = false;
        if (!connect_to_sensor()) {
            Serial.println("[BLE] Connection failed; restarting scan");
            NimBLEDevice::getScan()->start(0, nullptr, false);
        }
    } else if (!g_ble_connected && !NimBLEDevice::getScan()->isScanning()) {
        NimBLEDevice::getScan()->start(0, nullptr, false);
    }

    delay(5);
}
