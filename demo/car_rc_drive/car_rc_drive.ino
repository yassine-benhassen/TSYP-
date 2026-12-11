// CabinGuard car: RC control (FS-iA6B iBUS) + Wi-Fi page to tune the wheels live.
// RC: right stick up = speed (forward only), right stick left/right = steer,
//     SwA (CH5) = hazards, SwB (CH6) = horn. Signal lost -> stop + hazards.
// Wi-Fi: join "CabinGuard-Car" (password "cabinguard"), open http://192.168.4.1
// Settings are saved in flash. ESP32 core 2.x and 3.x.
#include <WiFi.h>
#include <WebServer.h>
#include <Preferences.h>

#define PIN_IBUS 40
#define PIN_ENA 15
#define PIN_IN1 4
#define PIN_IN2 5
#define PIN_ENB 16
#define PIN_IN3 6
#define PIN_IN4 7
#define PIN_LED_L 14
#define PIN_LED_R 21
#define PIN_BUZZ 41
#define CH_L 0
#define CH_R 1
#define PWM_FREQ 1000
#define DEADBAND 40
#define LOST_MS 200

// name, default, min, max, label
#define FIELDS(X) \
  X(balL, 150, 0, 255, "Left balance (Wi-Fi straight value)") \
  X(balR, 170, 0, 255, "Right balance (Wi-Fi straight value)") \
  X(minPwm, 90, 0, 255, "Min PWM (lowest that moves)") \
  X(maxPwm, 230, 0, 255, "Max PWM (top speed)") \
  X(steer, 50, 0, 100, "Steering strength %") \
  X(kickMs, 150, 0, 1000, "Kick-start ms") \
  X(invL, 0, 0, 1, "Invert left (0/1)") \
  X(invR, 0, 0, 1, "Invert right (0/1)")

struct Settings {
#define X(n, d, lo, hi, lbl) int n = d;
  FIELDS(X)
#undef X
} S;

Preferences prefs;
WebServer server(80);
uint16_t ch[14];
unsigned long lastFrame = 0, kickUntil = 0, testUntil = 0;
bool armed = false, wasMoving = false;
int outL = 0, outR = 0;
float thrNow = 0, strNow = 0;

// ---------- iBUS ----------
uint8_t buf[32]; int idx = 0;
void readIBus() {
  while (Serial1.available()) {
    uint8_t b = Serial1.read();
    if (idx == 0 && b != 0x20) continue;
    if (idx == 1 && b != 0x40) { idx = 0; continue; }
    buf[idx++] = b;
    if (idx == 32) {
      idx = 0;
      uint16_t sum = 0xFFFF;
      for (int i = 0; i < 30; i++) sum -= buf[i];
      if (sum != (uint16_t)(buf[30] | (buf[31] << 8))) continue;
      for (int i = 0; i < 14; i++) ch[i] = buf[2 + i * 2] | ((buf[3 + i * 2] & 0x0F) << 8);
      lastFrame = millis();
    }
  }
}

// ---------- motors ----------
void pwmSetup(int pin, int c) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcAttach(pin, PWM_FREQ, 8);
#else
  ledcSetup(c, PWM_FREQ, 8); ledcAttachPin(pin, c);
#endif
}
void pwmWrite(int pin, int c, int d) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  ledcWrite(pin, d);
#else
  ledcWrite(c, d);
#endif
}
void motor(int en, int c, int a, int b, int v, bool inv) {
  v = constrain(v, 0, 255);
  if (v == 0) { digitalWrite(a, LOW); digitalWrite(b, LOW); pwmWrite(en, c, 0); return; }
  digitalWrite(a, inv ? LOW : HIGH); digitalWrite(b, inv ? HIGH : LOW); pwmWrite(en, c, v);
}
void motors(int l, int r) {
  outL = l; outR = r;
  motor(PIN_ENA, CH_L, PIN_IN1, PIN_IN2, l, S.invL);
  motor(PIN_ENB, CH_R, PIN_IN3, PIN_IN4, r, S.invR);
}

float stick(uint16_t us) {
  int d = (int)us - 1500;
  if (abs(d) < DEADBAND) return 0;
  d = d > 0 ? d - DEADBAND : d + DEADBAND;
  return constrain(d / (500.0f - DEADBAND), -1.0f, 1.0f);
}
int wheelPwm(float v, int bal) {
  if (v < 0.02f) return 0;
  int big = max(1, max(S.balL, S.balR));
  float k = (float)bal / big;
  int p = S.minPwm + (int)((S.maxPwm - S.minPwm) * min(v, 1.0f));
  return max(S.minPwm, (int)(p * k));
}

// ---------- settings ----------
void loadS() {
  prefs.begin("rcw", true);
#define X(n, d, lo, hi, lbl) S.n = prefs.getInt(#n, d);
  FIELDS(X)
#undef X
  prefs.end();
}
void saveS() {
  prefs.begin("rcw", false);
#define X(n, d, lo, hi, lbl) prefs.putInt(#n, S.n);
  FIELDS(X)
#undef X
  prefs.end();
}

// ---------- page ----------
const char PAGE[] PROGMEM = R"rawliteral(
<!DOCTYPE html><html><head><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Car RC setup</title><style>
body{font-family:sans-serif;background:#111;color:#eee;margin:0;padding:12px}
h2{color:#7cf;font-size:18px;margin:6px 0}.box{background:#222;border-radius:10px;padding:10px;margin-bottom:10px}
.big{font-size:20px;font-weight:bold}.ok{color:#4e4}.bad{color:#f55}
.f{margin:8px 0}.f label{display:block;font-size:13px;color:#aaa}
.f input[type=range]{width:70%;vertical-align:middle}.f b{font-size:18px;display:inline-block;width:50px;text-align:right}
button{font-size:18px;padding:14px;border:0;border-radius:8px;margin:4px 0;width:100%;color:#fff;background:#357}
.go{background:#2a7}.stop{background:#c22}
</style></head><body>
<h2>CabinGuard car - RC + tuning</h2>
<div class="box">
<div class="big">RC: <span id="rc"></span></div>
<div>speed <b id="thr"></b> &nbsp; steer <b id="str"></b></div>
<div>PWM left <b id="pl"></b> &nbsp; right <b id="pr"></b></div>
</div>
<div class="box" id="set"></div>
<button onclick="save()">Save settings</button>
<button class="go" onclick="fetch('/test')">Test straight 3 s (no RC needed)</button>
<button class="stop" onclick="fetch('/stop')">STOP</button>
<div id="msg" style="text-align:center"></div>
<div style="font-size:13px;color:#aaa">Car goes RIGHT: raise Right balance or lower Left. Car goes LEFT: the opposite. Changes apply live.</div>
<script>
const $=id=>document.getElementById(id);
let F=[];
const send=(n,v)=>fetch('/set?'+n+'='+v);
fetch('/settings').then(r=>r.json()).then(list=>{F=list;$('set').innerHTML=list.map(f=>
 '<div class="f"><label>'+f.label+'</label><b id="v_'+f.name+'">'+f.value+'</b> '+
 '<input type="range" id="f_'+f.name+'" min="'+f.min+'" max="'+f.max+'" value="'+f.value+'" '+
 'oninput="$(\'v_'+f.name+'\').innerText=this.value" onchange="send(\''+f.name+'\',this.value)"></div>').join('');});
const save=()=>fetch('/save').then(r=>r.text()).then(t=>{$('msg').innerText=t;setTimeout(()=>$('msg').innerText='',2000);});
const poll=()=>fetch('/state').then(r=>r.json()).then(s=>{
 $('rc').innerHTML=s.lost?'<span class="bad">NO SIGNAL</span>':(s.armed?'<span class="ok">ARMED</span>':'center the stick');
 $('thr').innerText=s.thr;$('str').innerText=s.str;$('pl').innerText=s.l;$('pr').innerText=s.r;
}).catch(()=>{}).finally(()=>setTimeout(poll,250));
poll();
</script></body></html>
)rawliteral";

void handleSettings() {
  String j = "[";
#define X(n, d, lo, hi, lbl) j += String("{\"name\":\"") + #n + "\",\"label\":\"" + lbl + "\",\"min\":" + lo + ",\"max\":" + hi + ",\"value\":" + S.n + "},";
  FIELDS(X)
#undef X
  j.remove(j.length() - 1);
  server.send(200, "application/json", j + "]");
}
void handleSet() {
#define X(n, d, lo, hi, lbl) if (server.hasArg(#n)) S.n = constrain(server.arg(#n).toInt(), lo, hi);
  FIELDS(X)
#undef X
  server.send(200, "text/plain", "ok");
}

// ---------- setup / loop ----------
void setup() {
  Serial.begin(115200);
  Serial1.begin(115200, SERIAL_8N1, PIN_IBUS, -1);
  int outs[] = {PIN_IN1, PIN_IN2, PIN_IN3, PIN_IN4, PIN_LED_L, PIN_LED_R, PIN_BUZZ};
  for (int p : outs) { pinMode(p, OUTPUT); digitalWrite(p, LOW); }
  pwmSetup(PIN_ENA, CH_L); pwmSetup(PIN_ENB, CH_R);
  loadS();
  motors(0, 0);
  for (int i = 0; i < 14; i++) ch[i] = 1500;
  ch[4] = ch[5] = 1000;

  WiFi.softAP("CabinGuard-Car", "cabinguard");
  server.on("/", []() { server.send_P(200, "text/html", PAGE); });
  server.on("/settings", handleSettings);
  server.on("/set", handleSet);
  server.on("/save", []() { saveS(); server.send(200, "text/plain", "saved"); });
  server.on("/test", []() { testUntil = millis() + 3000; kickUntil = millis() + S.kickMs; server.send(200, "text/plain", "ok"); });
  server.on("/stop", []() { testUntil = 0; motors(0, 0); server.send(200, "text/plain", "ok"); });
  server.on("/state", []() {
    bool lost = (lastFrame == 0) || (millis() - lastFrame > LOST_MS);
    server.send(200, "application/json", "{\"lost\":" + String(lost) + ",\"armed\":" + String(armed) +
                ",\"thr\":" + String(thrNow, 2) + ",\"str\":" + String(strNow, 2) +
                ",\"l\":" + String(outL) + ",\"r\":" + String(outR) + "}");
  });
  server.begin();
  Serial.println("Wi-Fi CabinGuard-Car / cabinguard -> http://192.168.4.1");
}

void loop() {
  server.handleClient();
  readIBus();
  unsigned long now = millis();
  bool lost = (lastFrame == 0) || (now - lastFrame > LOST_MS);
  float thr = max(0.0f, stick(ch[1]));
  float str = stick(ch[0]);
  thrNow = thr; strNow = str;

  if (lost) armed = false;
  else if (!armed && thr == 0 && str == 0) armed = true;

  int l = 0, r = 0;
  if (now < testUntil) {                      // Wi-Fi straight test at 70 % speed
    l = wheelPwm(0.7f, S.balL);
    r = wheelPwm(0.7f, S.balR);
  } else if (armed && thr > 0) {
    float s = str * (S.steer / 100.0f) * thr;
    l = wheelPwm(constrain(thr + s, 0.0f, 1.0f), S.balL);
    r = wheelPwm(constrain(thr - s, 0.0f, 1.0f), S.balR);
  }
  if ((l || r) && !wasMoving) kickUntil = now + S.kickMs;
  if (now < kickUntil && (l || r)) { l = l ? 255 : 0; r = r ? 255 : 0; }
  wasMoving = (l || r);
  motors(l, r);

  bool hazards = (!lost && ch[4] > 1700) || (lost && now >= testUntil);
  bool blink = (now / 400) % 2;
  digitalWrite(PIN_LED_L, hazards && blink);
  digitalWrite(PIN_LED_R, hazards && blink);
  digitalWrite(PIN_BUZZ, !lost && ch[5] > 1700);
  delay(2);
}
