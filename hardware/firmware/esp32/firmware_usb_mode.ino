// Firmware stub for USB provisioning mode
#include <Preferences.h>
#include <esp_system.h>
#include <ArduinoJson.h>

Preferences prefs;
bool credentialsStored = false;
bool provisioningComplete = false;

void finishProvisioning() {
  if (provisioningComplete) {
    return;
  }
  provisioningComplete = true;
  prefs.end();
  Serial.println("OK");
  Serial.flush();
  delay(100);
  ESP.restart();
}

void handleWifiCredentials(const String &line) {
  int ssidPos = line.indexOf("WIFI_SSID:");
  int passPos = line.indexOf("WIFI_PASS:");
  int tokenPos = line.indexOf("TOKEN:");
  int hostPos = line.indexOf("HOST:");
  int namePos = line.indexOf("NAME:");
  if (ssidPos < 0 || passPos < 0) {
    return;
  }

  int ssidStart = ssidPos + 10;
  int comma = line.indexOf(',', ssidStart);
  if (comma == -1 || comma > passPos) {
    comma = passPos - 1;
  }
  String ssid = line.substring(ssidStart, comma);

  int passStart = passPos + 10;
  comma = line.indexOf(',', passStart);
  if (comma == -1) comma = line.length();
  String pass = line.substring(passStart, comma);

  prefs.putString("ssid", ssid);
  prefs.putString("pass", pass);

  if (tokenPos >= 0) {
    int start = tokenPos + 6;
    int end = line.indexOf(',', start);
    if (end == -1) end = line.length();
    prefs.putString("token", line.substring(start, end));
  }
  if (hostPos >= 0) {
    int start = hostPos + 5;
    int end = line.indexOf(',', start);
    if (end == -1) end = line.length();
    prefs.putString("host", line.substring(start, end));
  }
  if (namePos >= 0) {
    int start = namePos + 5;
    int end = line.indexOf(',', start);
    if (end == -1) end = line.length();
    prefs.putString("name", line.substring(start, end));
  }
  credentialsStored = true;
}

void handlePinSchema(const String &line) {
  if (!credentialsStored) {
    Serial.println("ERROR:CREDS");
    Serial.flush();
    return;
  }

  String schema = line.substring(10);
  schema.trim();
  if (schema.length() == 0) {
    schema = "null";
  }

  DynamicJsonDocument doc(2048);
  DeserializationError err = deserializeJson(doc, schema);
  if (err) {
    Serial.println("ERROR:JSON");
    Serial.flush();
    return;
  }

  if (doc.isNull()) {
    prefs.remove("pin_schema");
  } else {
    prefs.putString("pin_schema", schema);
  }

  finishProvisioning();
}

void setup() {
  Serial.begin(115200);
  prefs.begin("wifi", false); // read/write namespace
}

void loop() {
  if (provisioningComplete) {
    return;
  }

  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    line.trim();
    if (line.startsWith("PINSCHEMA:")) {
      handlePinSchema(line);
    } else if (!credentialsStored) {
      handleWifiCredentials(line);
    }
  }
}
