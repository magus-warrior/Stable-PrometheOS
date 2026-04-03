// Firmware stub for Wi-Fi mode
#include <WiFi.h>
#include <HTTPClient.h>
#include <WebServer.h>
#include <Preferences.h>
#include <ArduinoJson.h>
#include <DHT.h>
#include <Adafruit_PWMServoDriver.h>
#include <Wire.h>
#include <SPI.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>

Preferences prefs;
Preferences schemaPrefs;
String ssid, pass, token, host, name;
WebServer server(8266);
WiFiClient httpClient;
WiFiClientSecure httpsClient;
WiFiClient mqttNetClient;
PubSubClient mqttClient(mqttNetClient);

bool mqttConfigured = false;
String mqttHost;
uint16_t mqttPort = 1883;
String mqttClientId;
String mqttUsername;
String mqttPassword;
String mqttStateTopic;
String mqttTelemetryTopic;
String mqttCmdTopic;
String mqttCmdAckTopic;
unsigned long lastMqttConnectAttempt = 0;
unsigned long mqttNextRetryIntervalMs = 2000;
unsigned long mqttLastFlushAt = 0;
unsigned long mqttDisconnectCount = 0;
unsigned long mqttDroppedTelemetryMessages = 0;
unsigned long mqttConsecutiveConnectFailures = 0;
int mqttLastConnectError = 0;
const unsigned long MQTT_BACKOFF_BASE_MS = 2000;
const unsigned long MQTT_BACKOFF_MAX_MS = 120000;
const unsigned long MQTT_FLUSH_INTERVAL_MS = 250;
const size_t MQTT_TELEMETRY_QUEUE_CAPACITY = 16;
const unsigned int MQTT_CREDENTIAL_REFRESH_THRESHOLD = 5;
const unsigned long MQTT_CREDENTIAL_REFRESH_COOLDOWN_MS = 60000;
unsigned long lastCredentialRefreshAttempt = 0;
const char* FIRMWARE_VERSION = "wifi_mode_v1";
const int COMMAND_SCHEMA_VERSION = 1;
const int MESSAGE_ENVELOPE_VERSION = 1;

const unsigned long WIFI_CONNECT_TIMEOUT = 15000;
const unsigned long WIFI_RETRY_INTERVAL = 30000;
const unsigned long REGISTER_RETRY_INTERVAL = 30000;
const unsigned long SERIAL_DIAGNOSTIC_INTERVAL = 15000;
const size_t REGISTRATION_ERROR_MAX = 160;
const uint32_t PWM_FREQUENCY = 5000;
const uint8_t PWM_RESOLUTION_BITS = 8;

String lastRegistrationError = "none";
String lastRegisterHttpBody;
int lastRegisterHttpCode = -1;
wl_status_t lastWiFiStatus = WL_IDLE_STATUS;
unsigned long wifiConnectAttempts = 0;
unsigned long registerAttempts = 0;
unsigned long lastDiagnosticLog = 0;

struct TelemetryEntry {
  String payload;
};

TelemetryEntry telemetryQueue[MQTT_TELEMETRY_QUEUE_CAPACITY];
size_t telemetryQueueHead = 0;
size_t telemetryQueueCount = 0;

unsigned long boundedRandom(unsigned long maxExclusive) {
  if (maxExclusive == 0) {
    return 0;
  }
  return (unsigned long)(esp_random() % maxExclusive);
}

void enqueueTelemetry(const String& payload) {
  if (MQTT_TELEMETRY_QUEUE_CAPACITY == 0) {
    return;
  }
  if (telemetryQueueCount == MQTT_TELEMETRY_QUEUE_CAPACITY) {
    telemetryQueueHead = (telemetryQueueHead + 1) % MQTT_TELEMETRY_QUEUE_CAPACITY;
    telemetryQueueCount--;
    mqttDroppedTelemetryMessages++;
  }
  size_t idx = (telemetryQueueHead + telemetryQueueCount) % MQTT_TELEMETRY_QUEUE_CAPACITY;
  telemetryQueue[idx].payload = payload;
  telemetryQueueCount++;
}

bool flushOneQueuedTelemetry() {
  if (!mqttConfigured || !mqttClient.connected() || mqttTelemetryTopic.length() == 0 || telemetryQueueCount == 0) {
    return false;
  }
  unsigned long now = millis();
  if (now - mqttLastFlushAt < MQTT_FLUSH_INTERVAL_MS) {
    return false;
  }
  TelemetryEntry& entry = telemetryQueue[telemetryQueueHead];
  bool published = mqttClient.publish(mqttTelemetryTopic.c_str(), entry.payload.c_str(), false);
  if (!published) {
    return false;
  }
  telemetryQueueHead = (telemetryQueueHead + 1) % MQTT_TELEMETRY_QUEUE_CAPACITY;
  telemetryQueueCount--;
  mqttLastFlushAt = now;
  return true;
}

// --- Pin configuration system ---
struct PinConfig {
  uint8_t mode;
  int lastValue;
};

PinConfig pinConfigs[40];           // tracks current mode for each pin
int pwmPinChannel[40];              // map pin -> PWM channel
bool pwmChannelUsed[16];            // 16 available PWM channels on ESP32
int i2cSDA = -1, i2cSCL = -1;       // I2C pin tracking
int spiMOSI = -1, spiMISO = -1, spiSCLK = -1, spiCS = -1; // SPI pin tracking

bool isI2CPin(int pin) {
  return (i2cSDA >= 0 && pin == i2cSDA) || (i2cSCL >= 0 && pin == i2cSCL);
}

// PCA9685 driver instance; initialized when first used
Adafruit_PWMServoDriver pca9685;
bool pcaInitialized = false;
int pcaAddress = 0x40;

bool recoveryMode = false;
bool registered = false;
unsigned long lastWiFiAttempt = 0;
unsigned long lastRegisterAttempt = 0;

void setPinMode(int pin, uint8_t mode) {
  if (pin < 0 || pin >= 40) return;
  if (isI2CPin(pin)) return;  // leave active I2C pins untouched
  pinMode(pin, mode);
  pinConfigs[pin].mode = mode;
}

void digitalControl(int pin, int state) {
  setPinMode(pin, OUTPUT);
  digitalWrite(pin, state);
  if (pin >= 0 && pin < 40) {
    pinConfigs[pin].lastValue = state;
  }
}

void analogControl(int pin, int value) {
  if (pin < 0 || pin >= 40) return;
  setPinMode(pin, OUTPUT);
  int ch = pwmPinChannel[pin];
  if (ch < 0) {
    for (int i = 0; i < 16; i++) {
      if (!pwmChannelUsed[i]) {
        if (!ledcAttachChannel(pin, PWM_FREQUENCY, PWM_RESOLUTION_BITS, i)) {
          return;
        }
        pwmPinChannel[pin] = i;
        pwmChannelUsed[i] = true;
        ch = i;
        break;
      }
    }
  }
  if (ch >= 0) {
    ledcWriteChannel(ch, value);
  }
}

int readPin(int pin) {
  if (pin < 0 || pin >= 40) return 0;
  return digitalRead(pin);
}

void configureI2C(int sda, int scl) {
  i2cSDA = sda;
  i2cSCL = scl;
  Wire.begin(sda, scl);
}

void configureSPI(int mosi, int miso, int sclk, int cs) {
  spiMOSI = mosi;
  spiMISO = miso;
  spiSCLK = sclk;
  spiCS = cs;
  SPI.begin(sclk, miso, mosi, cs);
}


String wifiStatusToText(wl_status_t status) {
  switch (status) {
    case WL_CONNECTED:
      return "connected";
    case WL_NO_SSID_AVAIL:
      return "ssid_not_found";
    case WL_CONNECT_FAILED:
      return "connect_failed";
    case WL_CONNECTION_LOST:
      return "connection_lost";
    case WL_DISCONNECTED:
      return "disconnected";
    case WL_IDLE_STATUS:
      return "idle";
    default:
      return String("code_") + String((int)status);
  }
}

void setRegistrationError(const String &msg) {
  if (msg.length() > REGISTRATION_ERROR_MAX) {
    lastRegistrationError = msg.substring(0, REGISTRATION_ERROR_MAX);
  } else {
    lastRegistrationError = msg;
  }
}

void printHealthToSerial() {
  String wifiText = wifiStatusToText(WiFi.status());
  String ipText = WiFi.localIP().toString();
  Serial.printf(
    "[ESP32][HEALTH] wifi=%s ip=%s rssi=%d registered=%s recovery=%s wifi_attempts=%lu register_attempts=%lu last_http=%d last_error=%s mqtt_disconnects=%lu telemetry_queued=%u telemetry_dropped=%lu mqtt_last_error=%d\n",
    wifiText.c_str(),
    ipText.c_str(),
    WiFi.RSSI(),
    registered ? "true" : "false",
    recoveryMode ? "true" : "false",
    wifiConnectAttempts,
    registerAttempts,
    lastRegisterHttpCode,
    lastRegistrationError.c_str(),
    mqttDisconnectCount,
    (unsigned int)telemetryQueueCount,
    mqttDroppedTelemetryMessages,
    mqttLastConnectError
  );
}

void processSerialCommand() {
  if (!Serial.available()) {
    return;
  }
  String line = Serial.readStringUntil('\n');
  line.trim();
  line.toLowerCase();
  if (line == "status" || line == "health" || line == "diag") {
    printHealthToSerial();
    return;
  }
  if (line == "help") {
    Serial.println("[ESP32][CMD] Available: status | health | diag | help");
    return;
  }
}

void handleHealth() {
  DynamicJsonDocument doc(512);
  doc["name"] = name;
  doc["registered"] = registered;
  doc["recovery_mode"] = recoveryMode;
  doc["wifi_status"] = wifiStatusToText(WiFi.status());
  doc["wifi_ip"] = WiFi.localIP().toString();
  doc["wifi_rssi"] = WiFi.RSSI();
  doc["wifi_attempts"] = wifiConnectAttempts;
  doc["register_attempts"] = registerAttempts;
  doc["last_register_http_code"] = lastRegisterHttpCode;
  doc["last_register_error"] = lastRegistrationError;
  doc["mqtt_disconnect_count"] = mqttDisconnectCount;
  doc["mqtt_queued_messages"] = telemetryQueueCount;
  doc["mqtt_dropped_messages"] = mqttDroppedTelemetryMessages;
  doc["mqtt_last_connect_error"] = mqttLastConnectError;
  if (lastRegisterHttpBody.length() > 0) {
    doc["last_register_http_body"] = lastRegisterHttpBody;
  }
  String out;
  serializeJson(doc, out);
  server.send(200, "application/json", out);
}

bool connectToWiFiWithTimeout() {
  wifiConnectAttempts++;
  Serial.printf("[ESP32][WIFI] Attempting connection (attempt %lu) to SSID '%s'...\n", wifiConnectAttempts, ssid.c_str());
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid.c_str(), pass.c_str());
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < WIFI_CONNECT_TIMEOUT) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    lastWiFiStatus = WL_CONNECTED;
    setRegistrationError("none");
    Serial.print("[ESP32][WIFI] Connected. IP address: ");
    Serial.println(WiFi.localIP());
    registered = false;  // force re-registration on reconnect
    lastWiFiAttempt = millis();
    return true;
  }

  lastWiFiStatus = WiFi.status();
  String reason = wifiStatusToText(lastWiFiStatus);
  setRegistrationError(String("wifi_connect_timeout:") + reason);
  Serial.printf("[ESP32][ERROR] WiFi connection timed out (status=%s).\n", reason.c_str());
  return false;
}

void startRecoveryMode() {
  if (recoveryMode) return;
  recoveryMode = true;
  Serial.println("[ESP32][WARN] Entering recovery mode: starting captive portal");
  WiFi.softAP("ESP32-Recovery");
  Serial.print("[ESP32][WARN] Connect to AP IP: ");
  Serial.println(WiFi.softAPIP());
}

void stopRecoveryMode() {
  if (!recoveryMode) return;
  Serial.println("[ESP32][WIFI] Exiting recovery mode; WiFi restored");
  WiFi.softAPdisconnect(true);
  recoveryMode = false;
}

void handlePin() {
  if (!server.hasArg("plain")) {
    server.send(400, "application/json", "{\"error\":\"no body\"}");
    return;
  }
  StaticJsonDocument<256> doc;
  DeserializationError err = deserializeJson(doc, server.arg("plain"));
  if (err) {
    server.send(400, "application/json", "{\"error\":\"bad json\"}");
    return;
  }
  const char* tok = doc["token"] | "";
  if (String(tok) != token) {
    server.send(403, "application/json", "{\"error\":\"bad token\"}");
    return;
  }
  String action = String(doc["action"] | "");
  int pin = doc["pin"] | -1;
  if (isI2CPin(pin) && action != "i2c") {
    server.send(409, "application/json", "{\"error\":\"pin reserved for i2c\"}");
    return;
  }
  bool requiresPin = action == "read" || action == "write" || action == "analog" || action == "mode"
    || action == "dht22" || action == "setup" || action == "state";
  if (requiresPin && (pin < 0 || pin >= 40)) {
    server.send(400, "application/json", "{\"error\":\"bad pin\"}");
    return;
  }
  if (action == "setup") {
    String modeStr = String(doc["mode"] | "");
    if (modeStr == "INPUT") {
      setPinMode(pin, INPUT);
    } else if (modeStr == "OUTPUT") {
      setPinMode(pin, OUTPUT);
    } else {
      server.send(400, "application/json", "{\"error\":\"bad mode\"}");
      return;
    }
    server.send(200, "application/json", "{\"ok\":true}");
  } else if (action == "state") {
    if (pinConfigs[pin].mode == OUTPUT) {
      setPinMode(pin, OUTPUT);
      digitalWrite(pin, pinConfigs[pin].lastValue);
    }
    int val = readPin(pin);
    StaticJsonDocument<32> res;
    res["value"] = val;
    String out;
    serializeJson(res, out);
    server.send(200, "application/json", out);
  } else if (action == "read") {
    setPinMode(pin, INPUT);
    int val = readPin(pin);
    StaticJsonDocument<32> res;
    res["value"] = val;
    String out;
    serializeJson(res, out);
    server.send(200, "application/json", out);
  } else if (action == "write" && doc.containsKey("value")) {
    int value = doc["value"];
    digitalControl(pin, value);
    server.send(200, "application/json", "{\"ok\":true}");
  } else if (action == "analog" && doc.containsKey("value")) {
    int value = doc["value"];
    analogControl(pin, value);
    server.send(200, "application/json", "{\"ok\":true}");
  } else if (action == "mode" && doc.containsKey("mode")) {
    int mode = doc["mode"];
    setPinMode(pin, mode);
    server.send(200, "application/json", "{\"ok\":true}");
  } else if (action == "i2c" && doc.containsKey("sda") && doc.containsKey("scl")) {
    configureI2C(doc["sda"], doc["scl"]);
    server.send(200, "application/json", "{\"ok\":true}");
  } else if (action == "spi" && doc.containsKey("mosi") && doc.containsKey("miso") && doc.containsKey("sclk") && doc.containsKey("cs")) {
    configureSPI(doc["mosi"], doc["miso"], doc["sclk"], doc["cs"]);
    server.send(200, "application/json", "{\"ok\":true}");
  } else if (action == "dht22") {
    DHT dht(pin, DHT22);
    dht.begin();
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (isnan(t) || isnan(h)) {
      server.send(500, "application/json", "{\"error\":\"sensor\"}");
    } else {
      StaticJsonDocument<64> res;
      res["temperature"] = t;
      res["humidity"] = h;
      String out;
      serializeJson(res, out);
      server.send(200, "application/json", out);
    }
  } else if (action == "pca9685") {
    const char* cmd = doc["cmd"] | "";
    int channel = doc["channel"] | -1;
    int address = doc["address"] | 0x40;
    if (!pcaInitialized || address != pcaAddress) {
      pca9685 = Adafruit_PWMServoDriver(address);
      pca9685.begin();
      pca9685.setPWMFreq(50); // default servo frequency
      pcaInitialized = true;
      pcaAddress = address;
    }
    if (String(cmd) == "setup") {
      server.send(200, "application/json", "{\"ok\":true}");
    } else if (String(cmd) == "angle" && doc.containsKey("angle")) {
      float angle = doc["angle"];
      int pulse = map((int)angle, 0, 180, 500, 2500);
      pca9685.writeMicroseconds(channel, pulse);
      server.send(200, "application/json", "{\"ok\":true}");
    } else if (String(cmd) == "duty" && doc.containsKey("duty")) {
      float duty = doc["duty"];
      if (duty < 0) duty = 0;
      if (duty > 100) duty = 100;
      int off = int(duty / 100 * 4095);
      pca9685.setPWM(channel, 0, off);
      server.send(200, "application/json", "{\"ok\":true}");
    } else {
      server.send(400, "application/json", "{\"error\":\"bad request\"}");
    }
  } else {
    server.send(400, "application/json", "{\"error\":\"bad request\"}");
  }
}

void handleSchemaUpdate() {
  if (!server.hasArg("plain")) {
    server.send(400, "text/plain", "ERROR:no body");
    return;
  }
  String payload = server.arg("plain");
  payload.trim();
  if (!payload.startsWith("PINSCHEMA:")) {
    server.send(400, "text/plain", "ERROR:format");
    return;
  }
  String schema = payload.substring(10);
  if (schema.length() == 0) {
    schema = "null";
  }
  DynamicJsonDocument doc(2048);
  DeserializationError err = deserializeJson(doc, schema);
  if (err) {
    server.send(400, "text/plain", "ERROR:json");
    return;
  }
  schemaPrefs.begin("wifi", false);
  if (doc.isNull()) {
    schemaPrefs.remove("pin_schema");
  } else {
    schemaPrefs.putString("pin_schema", schema);
  }
  schemaPrefs.end();
  server.send(200, "text/plain", "OK");
}


void publishMqttPresenceState(const char* stateValue) {
  if (!mqttConfigured || !mqttClient.connected() || mqttStateTopic.length() == 0) {
    return;
  }
  DynamicJsonDocument stateDoc(320);
  stateDoc["v"] = MESSAGE_ENVELOPE_VERSION;
  stateDoc["ts"] = String(millis());
  stateDoc["device_id"] = name;
  stateDoc["msg_id"] = String((uint32_t)esp_random(), HEX);
  stateDoc["type"] = "state";
  JsonObject data = stateDoc.createNestedObject("data");
  data["state"] = stateValue;
  data["firmware_version"] = FIRMWARE_VERSION;
  String payload;
  serializeJson(stateDoc, payload);
  mqttClient.publish(mqttStateTopic.c_str(), payload.c_str(), true);
}

void publishTelemetryOrQueue(const String& payload) {
  if (!mqttConfigured || mqttTelemetryTopic.length() == 0) {
    return;
  }
  if (mqttClient.connected()) {
    if (telemetryQueueCount == 0 && mqttClient.publish(mqttTelemetryTopic.c_str(), payload.c_str(), false)) {
      return;
    }
  }
  enqueueTelemetry(payload);
}

bool registerWithServer();

void publishCommandAck(const String& correlationId, bool ok, const char* errorMsg, int value = 0, bool includeValue = false) {
  if (!mqttConfigured || !mqttClient.connected() || mqttCmdAckTopic.length() == 0) {
    return;
  }
  DynamicJsonDocument ackDoc(512);
  ackDoc["v"] = MESSAGE_ENVELOPE_VERSION;
  ackDoc["ts"] = String(millis());
  ackDoc["device_id"] = name;
  ackDoc["msg_id"] = String((uint32_t)esp_random(), HEX);
  ackDoc["type"] = "cmd_ack";
  JsonObject data = ackDoc.createNestedObject("data");
  data["schema_version"] = COMMAND_SCHEMA_VERSION;
  data["correlation_id"] = correlationId;
  data["ok"] = ok;
  if (!ok && errorMsg != nullptr) {
    data["error"] = errorMsg;
  }
  if (includeValue) {
    data["value"] = value;
  }
  String payload;
  serializeJson(ackDoc, payload);
  mqttClient.publish(mqttCmdAckTopic.c_str(), payload.c_str(), false);
}

void handleMqttMessage(char* topic, byte* payload, unsigned int length) {
  if (mqttCmdTopic.length() == 0 || String(topic) != mqttCmdTopic) {
    return;
  }
  DynamicJsonDocument doc(768);
  DeserializationError err = deserializeJson(doc, payload, length);
  if (err) {
    publishCommandAck("", false, "malformed_json");
    return;
  }

  int schemaVersion = doc["schema_version"] | -1;
  String correlationId = String((const char*)doc["correlation_id"] | "");
  String cmd = String((const char*)doc["cmd"] | "");
  JsonVariant params = doc["params"];
  if (schemaVersion != COMMAND_SCHEMA_VERSION || correlationId.length() == 0 || cmd.length() == 0 || params.isNull() || !params.is<JsonObject>()) {
    publishCommandAck(correlationId, false, "invalid_payload");
    return;
  }

  JsonObject p = params.as<JsonObject>();
  int pin = p["pin"] | -1;

  if (cmd == "write") {
    if (!p.containsKey("value") || pin < 0 || pin >= 40) {
      publishCommandAck(correlationId, false, "invalid_params");
      return;
    }
    int value = p["value"];
    digitalControl(pin, value);
    publishCommandAck(correlationId, true, nullptr);
    return;
  }

  if (cmd == "read") {
    if (pin < 0 || pin >= 40) {
      publishCommandAck(correlationId, false, "invalid_params");
      return;
    }
    setPinMode(pin, INPUT);
    int value = readPin(pin);
    publishCommandAck(correlationId, true, nullptr, value, true);
    return;
  }

  if (cmd == "mode") {
    if (!p.containsKey("mode") || pin < 0 || pin >= 40) {
      publishCommandAck(correlationId, false, "invalid_params");
      return;
    }
    int mode = p["mode"];
    setPinMode(pin, mode);
    publishCommandAck(correlationId, true, nullptr);
    return;
  }

  publishCommandAck(correlationId, false, "unsupported_cmd");
}

void connectMqttIfNeeded() {
  if (!mqttConfigured || mqttClient.connected()) {
    return;
  }
  unsigned long now = millis();
  if (now - lastMqttConnectAttempt < mqttNextRetryIntervalMs) {
    return;
  }
  lastMqttConnectAttempt = now;
  mqttClient.setServer(mqttHost.c_str(), mqttPort);

  DynamicJsonDocument willDoc(320);
  willDoc["v"] = MESSAGE_ENVELOPE_VERSION;
  willDoc["ts"] = String(millis());
  willDoc["device_id"] = name;
  willDoc["msg_id"] = String((uint32_t)esp_random(), HEX);
  willDoc["type"] = "state";
  JsonObject data = willDoc.createNestedObject("data");
  data["state"] = "offline";
  data["firmware_version"] = FIRMWARE_VERSION;
  String willPayload;
  serializeJson(willDoc, willPayload);

  bool connected = false;
  if (mqttUsername.length() > 0) {
    connected = mqttClient.connect(
      mqttClientId.c_str(),
      mqttUsername.c_str(),
      mqttPassword.c_str(),
      mqttStateTopic.c_str(),
      1,
      true,
      willPayload.c_str()
    );
  } else {
    connected = mqttClient.connect(
      mqttClientId.c_str(),
      mqttStateTopic.c_str(),
      1,
      true,
      willPayload.c_str()
    );
  }
  if (connected) {
    mqttConsecutiveConnectFailures = 0;
    mqttNextRetryIntervalMs = MQTT_BACKOFF_BASE_MS;
    mqttLastConnectError = 0;
    mqttClient.setCallback(handleMqttMessage);
    if (mqttCmdTopic.length() > 0) {
      mqttClient.subscribe(mqttCmdTopic.c_str(), 1);
    }
    publishMqttPresenceState("online");
    flushOneQueuedTelemetry();
    return;
  }

  mqttLastConnectError = mqttClient.state();
  mqttConsecutiveConnectFailures++;
  mqttDisconnectCount++;
  unsigned long nextBase = mqttNextRetryIntervalMs;
  if (nextBase >= (MQTT_BACKOFF_MAX_MS / 2)) {
    nextBase = MQTT_BACKOFF_MAX_MS;
  } else {
    nextBase *= 2;
  }
  if (nextBase < MQTT_BACKOFF_BASE_MS) {
    nextBase = MQTT_BACKOFF_BASE_MS;
  }
  mqttNextRetryIntervalMs = nextBase;
  unsigned long jitter = boundedRandom((mqttNextRetryIntervalMs / 4) + 1);
  mqttNextRetryIntervalMs += jitter;
  if (mqttNextRetryIntervalMs > MQTT_BACKOFF_MAX_MS) {
    mqttNextRetryIntervalMs = MQTT_BACKOFF_MAX_MS;
  }

  bool authOrConnFailure = mqttLastConnectError == MQTT_CONNECT_BAD_CREDENTIALS
    || mqttLastConnectError == MQTT_CONNECT_UNAUTHORIZED
    || mqttLastConnectError == MQTT_CONNECT_FAILED;
  if (authOrConnFailure
      && mqttConsecutiveConnectFailures >= MQTT_CREDENTIAL_REFRESH_THRESHOLD
      && now - lastCredentialRefreshAttempt >= MQTT_CREDENTIAL_REFRESH_COOLDOWN_MS) {
    lastCredentialRefreshAttempt = now;
    registered = false;
    setRegistrationError("mqtt_refresh_registration");
    registerWithServer();
  }
}

bool registerWithServer() {
  registerAttempts++;
  if (WiFi.status() != WL_CONNECTED) {
    setRegistrationError("register_skipped_wifi_disconnected");
    Serial.println("[ESP32][ERROR] Registration skipped: WiFi not connected");
    return false;
  }
  HTTPClient http;
  String url = host + "/api/esp32/register";
  String payload = String("{\"name\":\"") + name + "\",\"ip\":\"" + WiFi.localIP().toString() + "\",\"token\":\"" + token + "\",\"mac\":\"" + WiFi.macAddress() + "\"}";
  Serial.printf("[ESP32][REGISTER] Attempt %lu to %s\n", registerAttempts, url.c_str());
  if (url.startsWith("https://")) {
    httpsClient.setInsecure();
    http.begin(httpsClient, url);
  } else {
    http.begin(httpClient, url);
  }
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(payload);
  lastRegisterHttpCode = code;
  lastRegisterHttpBody = http.getString();
  http.end();
  if (code >= 200 && code < 300) {
    DynamicJsonDocument regDoc(2048);
    if (deserializeJson(regDoc, lastRegisterHttpBody) == DeserializationError::Ok) {
      JsonObject mqtt = regDoc["mqtt"];
      if (!mqtt.isNull()) {
        mqttHost = String((const char*)mqtt["host"] | "");
        mqttPort = (uint16_t)(mqtt["port"] | 1883);
        mqttClientId = String((const char*)mqtt["client_id"] | name);
        mqttUsername = String((const char*)mqtt["username"] | "");
        mqttPassword = token;
        mqttStateTopic = String((const char*)mqtt["topics"]["state"] | "");
        mqttTelemetryTopic = String((const char*)mqtt["topics"]["telemetry"] | "");
        mqttCmdTopic = String((const char*)mqtt["topics"]["cmd"] | "");
        mqttCmdAckTopic = String((const char*)mqtt["topics"]["cmd_ack"] | "");
        mqttConfigured = mqttHost.length() > 0 && mqttStateTopic.length() > 0 && mqttCmdTopic.length() > 0 && mqttCmdAckTopic.length() > 0;
      }
    }
    Serial.println("[ESP32][REGISTER] Registration acknowledged by server");
    registered = true;
    setRegistrationError("none");
    connectMqttIfNeeded();
    return true;
  }

  String body = lastRegisterHttpBody;
  body.replace("\n", " ");
  body.replace("\r", " ");
  if (body.length() > 96) {
    body = body.substring(0, 96);
  }
  String err = String("register_http_") + code;
  if (body.length() > 0) {
    err += ":" + body;
  }
  setRegistrationError(err);

  Serial.printf("[ESP32][ERROR] Registration failed (code=%d) body='%s'\n", code, body.c_str());
  return false;
}

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 40; i++) {
    pinConfigs[i].mode = INPUT;
    pinConfigs[i].lastValue = LOW;
    pwmPinChannel[i] = -1;
  }
  for (int i = 0; i < 16; i++) {
    pwmChannelUsed[i] = false;
  }

  prefs.begin("wifi", true);
  ssid = prefs.getString("ssid", "");
  pass = prefs.getString("pass", "");
  token = prefs.getString("token", "");
  host = prefs.getString("host", "http://homeauto.local");
  name = prefs.getString("name", "esp32");
  prefs.end();

  if (ssid.length() == 0) {
    setRegistrationError("missing_ssid");
    Serial.println("[ESP32][ERROR] No SSID configured in preferences.");
  }
  if (token.length() == 0 || host.length() == 0 || name.length() == 0) {
    setRegistrationError("missing_registration_config");
    Serial.println("[ESP32][ERROR] Registration config incomplete (token/host/name).");
  }

  if (!connectToWiFiWithTimeout()) {
    startRecoveryMode();
  }
  if (WiFi.status() == WL_CONNECTED) {
    registerWithServer();
  }
  lastWiFiAttempt = millis();
  lastRegisterAttempt = millis() - REGISTER_RETRY_INTERVAL;  // allow immediate retry if needed
  server.on("/pin", HTTP_POST, handlePin);
  server.on("/schema", HTTP_POST, handleSchemaUpdate);
  server.on("/health", HTTP_GET, handleHealth);
  server.begin();
  Serial.println("[ESP32][INFO] Serial commands available: status | health | diag | help");
}

unsigned long lastStatus = 0;

void sendStatus() {
  HTTPClient http;
  String url = host + "/api/esp32/status";
  String payload = String("{\"name\":\"") + name + "\",\"ip\":\"" + WiFi.localIP().toString() + "\"}";
  if (url.startsWith("https://")) {
    httpsClient.setInsecure();
    http.begin(httpsClient, url);
  } else {
    http.begin(httpClient, url);
  }
  http.addHeader("Content-Type", "application/json");
  http.POST(payload);
  http.end();

  DynamicJsonDocument telemetryDoc(384);
  telemetryDoc["v"] = MESSAGE_ENVELOPE_VERSION;
  telemetryDoc["ts"] = String(millis());
  telemetryDoc["device_id"] = name;
  telemetryDoc["msg_id"] = String((uint32_t)esp_random(), HEX);
  telemetryDoc["type"] = "telemetry";
  JsonObject data = telemetryDoc.createNestedObject("data");
  data["wifi_rssi"] = WiFi.RSSI();
  data["wifi_status"] = wifiStatusToText(WiFi.status());
  data["queued_messages"] = telemetryQueueCount;
  data["dropped_messages"] = mqttDroppedTelemetryMessages;
  String telemetryPayload;
  serializeJson(telemetryDoc, telemetryPayload);
  publishTelemetryOrQueue(telemetryPayload);
}

void loop() {
  processSerialCommand();
  if (WiFi.status() != WL_CONNECTED) {
    if (mqttClient.connected()) {
      publishMqttPresenceState("offline");
      mqttClient.disconnect();
      mqttDisconnectCount++;
    }
    lastWiFiStatus = WiFi.status();
    if (!recoveryMode) {
      startRecoveryMode();
    }
    if (millis() - lastWiFiAttempt > WIFI_RETRY_INTERVAL) {
      Serial.println("[ESP32][WIFI] Retrying WiFi connection...");
      if (connectToWiFiWithTimeout()) {
        stopRecoveryMode();
      }
      lastWiFiAttempt = millis();
    }
  } else {
    if (recoveryMode) {
      stopRecoveryMode();
    }
    if (!registered && millis() - lastRegisterAttempt > REGISTER_RETRY_INTERVAL) {
      registerWithServer();
      lastRegisterAttempt = millis();
    }
    connectMqttIfNeeded();
    mqttClient.loop();
    flushOneQueuedTelemetry();
    server.handleClient();
    if (millis() - lastStatus > 60000) {
      sendStatus();
      lastStatus = millis();
    }
    if (millis() - lastDiagnosticLog > SERIAL_DIAGNOSTIC_INTERVAL && lastRegistrationError != "none") {
      printHealthToSerial();
      lastDiagnosticLog = millis();
    }
  }
}
