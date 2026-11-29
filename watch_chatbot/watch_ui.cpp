#include "watch_app.h"

// ===========================================================================
// VallChat UI (rediseno HackEPS) - paleta, barra superior y pantallas.
// Solo usa primitivas de Arduino GFX: rectangulos, circulos y triangulos
// rellenos con colores planos. No toca audio, red, botones ni pines.
// ===========================================================================

// --- Paleta (valores tomados del diseno de Figma) --------------------------
static uint16_t vcBlack()      { return gfx->color565(0, 0, 0); }
static uint16_t vcSurface()    { return gfx->color565(20, 24, 28); }     // #14181C
static uint16_t vcSurface2()   { return gfx->color565(31, 38, 44); }     // #1F262C
static uint16_t vcLine()       { return gfx->color565(42, 50, 57); }     // #2A3239
static uint16_t vcText()       { return gfx->color565(255, 255, 255); }
static uint16_t vcMuted()      { return gfx->color565(154, 165, 174); }  // #9AA5AE
static uint16_t vcGreen()      { return gfx->color565(61, 220, 132); }   // #3DDC84
static uint16_t vcGreenDark()  { return gfx->color565(15, 61, 38); }     // #0F3D26
static uint16_t vcAmber()      { return gfx->color565(255, 176, 32); }   // #FFB020
static uint16_t vcAmberDark()  { return gfx->color565(26, 18, 0); }      // #1A1200
static uint16_t vcAmberBg()    { return gfx->color565(51, 38, 10); }     // #33260A
static uint16_t vcRed()        { return gfx->color565(255, 90, 79); }    // #FF5A4F
static uint16_t vcRedBg()      { return gfx->color565(58, 18, 16); }     // #3A1210
static uint16_t vcCyan()       { return gfx->color565(56, 189, 248); }   // #38BDF8
static uint16_t vcCyanDim()    { return gfx->color565(8, 26, 35); }      // cian 14 % sobre negro
static uint16_t vcCyanMid()    { return gfx->color565(16, 53, 69); }     // cian 28 % sobre negro
static uint16_t vcFeed()       { return gfx->color565(217, 164, 65); }   // pienso
static uint16_t vcFeedDark()   { return gfx->color565(166, 118, 38); }   // grano oscuro
static uint16_t vcMetal()      { return gfx->color565(201, 209, 217); }  // chapa del silo
static uint16_t vcMetalDark()  { return gfx->color565(120, 132, 142); }

// Radio de las burbujas. Radios muy grandes se ven escalonados en esta
// pantalla; 10 px es un buen compromiso. Bajadlo a 2 si no os convence.
static const int VC_BUBBLE_RADIUS = 0;   // pixel art: esquinas rectas

// Tipos de mensaje del asistente. El agente puede empezar Message_text con
// una etiqueta para que el reloj pinte la burbuja con color de estado.
// Sin etiqueta, el mensaje se pinta como una burbuja normal.
enum VcMessageKind {
  VC_MSG_NORMAL = 0,
  VC_MSG_OK = 1,         // "[OK] Pedido 1234 creado."
  VC_MSG_ERROR = 2,      // "[ERROR] El silo 1 admite 12.000 kg."
  VC_MSG_CONFIRM = 3,    // "[CONFIRMAR] 10.000 kg CC-31 ... ¿Confirmo?"
};

static int vcMessageKind(const String& text, String* body) {
  struct Tag { const char* tag; int kind; };
  static const Tag tags[] = {
    {"[OK]", VC_MSG_OK},
    {"[ERROR]", VC_MSG_ERROR},
    {"[CONFIRMAR]", VC_MSG_CONFIRM},
  };
  for (const Tag& t : tags) {
    if (text.startsWith(t.tag)) {
      if (body != nullptr) {
        *body = text.substring(strlen(t.tag));
        body->trim();
      }
      return t.kind;
    }
  }
  if (body != nullptr) {
    *body = text;
  }
  return VC_MSG_NORMAL;
}

static uint16_t vcKindAccent(int kind) {
  if (kind == VC_MSG_OK) return vcGreen();
  if (kind == VC_MSG_ERROR) return vcRed();
  if (kind == VC_MSG_CONFIRM) return vcAmber();
  return vcMuted();
}

static uint16_t vcKindBubble(int kind) {
  if (kind == VC_MSG_OK) return vcGreenDark();
  if (kind == VC_MSG_ERROR) return vcRedBg();
  if (kind == VC_MSG_CONFIRM) return vcAmberBg();
  return vcSurface2();
}

static const char* vcKindLabel(int kind) {
  if (kind == VC_MSG_OK) return "HECHO";
  if (kind == VC_MSG_ERROR) return "NO VALIDO";
  if (kind == VC_MSG_CONFIRM) return "CONFIRMA";
  return "";
}

// Traduce los colores clasicos que usa el resto del firmware a la paleta.
static uint16_t vcMapStatusColor(uint16_t color) {
  if (color == RGB565_RED) return vcRed();
  if (color == RGB565_GREEN) return vcGreen();
  if (color == RGB565_YELLOW) return vcAmber();
  if (color == RGB565_CYAN) return vcCyan();
  return vcText();
}

// Escribe texto centrado con la fuente nativa (con tildes) en una Y dada.
static void vcCenteredText(const String& text, int y, uint16_t color, int size) {
  drawCenteredLine(text, y, color, size);
}

static int vcTextWidth(const String& text, int size) {
  return utf8VisibleLength(text) * 6 * size;
}

// ===========================================================================
// PIXEL ART: todo se dibuja con "pixeles gordos" (bloques cuadrados) y
// esquinas rectas. Sprites definidos como texto: '.' = transparente,
// '#' = color 1, '+' = color 2, 'o' = color 3.
// ===========================================================================
static void vcSprite(const char* const rows[], int rowCount, int x, int y, int scale,
                     uint16_t c1, uint16_t c2, uint16_t c3) {
  for (int r = 0; r < rowCount; r++) {
    const char* row = rows[r];
    int c = 0;
    while (row[c] != '\0') {
      const char ch = row[c];
      int run = 1;
      while (row[c + run] == ch) {
        run++;
      }
      if (ch != '.') {
        const uint16_t col = (ch == '#') ? c1 : ((ch == '+') ? c2 : c3);
        gfx->fillRect(x + c * scale, y + r * scale, run * scale, scale, col);
      }
      c += run;
    }
  }
}

static int vcSpriteCols(const char* const rows[]) {
  return (int)strlen(rows[0]);
}

// Marco cuadrado de grosor t
static void vcFrame(int x, int y, int w, int h, int t, uint16_t color) {
  gfx->fillRect(x, y, w, t, color);
  gfx->fillRect(x, y + h - t, w, t, color);
  gfx->fillRect(x, y, t, h, color);
  gfx->fillRect(x + w - t, y, t, h, color);
}

// Linea de puntos pixel (separadores)
static void vcDottedLine(int x0, int x1, int y, int dot, uint16_t color) {
  for (int x = x0; x + dot <= x1; x += dot * 2) {
    gfx->fillRect(x, y, dot, dot, color);
  }
}

// --- Barra superior compacta (24 px): WiFi + hora | bateria ----------------
static const int VC_TOPBAR_H = 24;

static void vcDrawWifiIcon(int x, int yBottom, bool online) {
  for (int i = 0; i < 3; i++) {
    const int h = 4 + i * 4;
    const uint16_t c = online ? vcGreen() : (i == 0 ? vcRed() : vcLine());
    gfx->fillRect(x + i * 5, yBottom - h, 3, h, c);
  }
}

static void vcDrawTopBar(uint16_t bg) {
  gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, bg);
  // WiFi + hora + bateria, todo agrupado y centrado (la pantalla tiene esquinas curvas)
  drawBatteryIndicator();
  vcDottedLine(120, gfx->width() - 120, VC_TOPBAR_H - 2, 2, vcLine());
}

// --- Caja inferior cuadrada (estado o pista) --------------------------------
static void vcDrawBottomPill(const String& text, uint16_t accent, uint16_t boxBg, uint16_t textColor) {
  const String label = singleLineStatus(text);
  const int boxH = 34;
  const int textW = vcTextWidth(label, 2);
  const int boxW = constrain(textW + 50, 160, gfx->width() - 60);
  const int x = (gfx->width() - boxW) / 2;
  const int y = gfx->height() - boxH - 14;

  gfx->fillRect(x, y, boxW, boxH, boxBg);
  vcFrame(x, y, boxW, boxH, 2, accent);
  gfx->fillRect(x + 12, y + boxH / 2 - 4, 8, 8, accent);   // marcador cuadrado

  useUiTextStyle(textColor, boxBg);
  gfx->setCursor(x + 28, y + 9);
  printUiText(label);
}

// --- 1. Reposo: reloj grande -------------------------------------------------
static const char* const VC_SPRITE_SILO_MINI[] = {
  "...##...",
  "..####..",
  ".######.",
  "########",
  "#++++++#",
  "#oooooo#",
  "#oooooo#",
  "#oooooo#",
  ".#....#.",
};

static void vcDrawIdleClockScreen() {
  gfx->fillScreen(vcBlack());
  vcDrawTopBar(vcBlack());

  const String clock = currentSpainTimeText();
  vcCenteredText(clock, 150, vcText(), 10);

  const time_t now = time(nullptr);
  if (now >= 1700000000) {
    struct tm t;
    localtime_r(&now, &t);
    static const char* const days[] = {"Domingo", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"};
    static const char* const months[] = {"ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"};
    const String dateText = String(days[t.tm_wday]) + ", " + String(t.tm_mday) + " " + months[t.tm_mon];
    vcCenteredText(dateText, 250, vcMuted(), 3);
  }

  vcDottedLine(110, gfx->width() - 110, 292, 4, vcLine());

  // Mini silo pixel + nombre del asistente
  const int s = 5;
  const int spriteW = vcSpriteCols(VC_SPRITE_SILO_MINI) * s;
  const String brand = "VallChat";
  const int brandW = vcTextWidth(brand, 3);
  const int totalW = spriteW + 14 + brandW;
  const int bx = (gfx->width() - totalW) / 2;
  vcSprite(VC_SPRITE_SILO_MINI, 9, bx, 322, s, vcMetal(), vcMetalDark(), vcFeed());
  useChatTextStyle(vcGreen(), vcBlack());   // tamano 3
  gfx->setCursor(bx + spriteW + 14, 334);
  printUiText(brand);

  if (statusText.length() > 0) {
    vcDrawBottomPill(statusText, vcMapStatusColor(statusColor), vcBlack(), vcText());
  } else {
    vcDrawBottomPill("Pulsa BOOT y habla", vcGreen(), vcBlack(), vcText());
  }
}

// --- 2. Escuchando: cuadros cian con microfono pixel ---------------------------
static const char* const VC_SPRITE_MIC[] = {
  "...####...",
  "..######..",
  "..#+####..",
  "..#+####..",
  "..#+####..",
  "..######..",
  "#.######.#",
  "#.######.#",
  "#..####..#",
  "##......##",
  ".##....##.",
  "..######..",
  "....##....",
  "....##....",
  "..######..",
};

static void vcDrawListeningScreen() {
  gfx->fillScreen(vcBlack());
  vcDrawTopBar(vcBlack());

  const int cx = gfx->width() / 2;
  const int cy = 190;
  gfx->fillRect(cx - 108, cy - 108, 216, 216, vcCyanDim());
  gfx->fillRect(cx - 84, cy - 84, 168, 168, vcCyanMid());
  gfx->fillRect(cx - 60, cy - 60, 120, 120, vcCyan());

  const int s = 6;
  const int mw = vcSpriteCols(VC_SPRITE_MIC) * s;
  const int mh = 15 * s;
  vcSprite(VC_SPRITE_MIC, 15, cx - mw / 2, cy - mh / 2, s, vcBlack(), vcCyanMid(), vcBlack());

  vcCenteredText("Te escucho...", 332, vcText(), 3);

  // Onda de audio en bloques (estatica: no animamos mientras graba)
  static const int bars[] = {2, 4, 6, 3, 5, 2, 4, 1, 3};
  const int cell = 6;
  const int gap = 6;
  const int n = 9;
  const int total = n * cell + (n - 1) * gap;
  int x = cx - total / 2;
  const int baseY = 400;
  for (int i = 0; i < n; i++) {
    const int h = bars[i] * cell;
    gfx->fillRect(x, baseY - h / 2, cell, h, vcCyan());
    x += cell + gap;
  }

  vcDrawBottomPill("BOOT envia - PWR cancela", vcCyan(), vcBlack(), vcMuted());
}

// --- 3. Procesando: silo pixel que se va llenando de pienso -------------------
// Todo alineado a una rejilla de SILO_P x SILO_P pixeles.
static const int SILO_P = 6;
static const int SILO_COLS = 18;                       // ancho del cuerpo en celdas
static const int SILO_ROWS = 24;                       // alto del cuerpo en celdas
static const int SILO_CX = 205;
static const int SILO_BODY_X = SILO_CX - (SILO_COLS * SILO_P) / 2;
static const int SILO_BODY_Y = 150;
static const int SILO_BODY_W = SILO_COLS * SILO_P;
static const int SILO_BODY_H = SILO_ROWS * SILO_P;
static const int SILO_IN_X = SILO_BODY_X + SILO_P;
static const int SILO_IN_Y = SILO_BODY_Y + SILO_P;
static const int SILO_IN_COLS = SILO_COLS - 2;
static const int SILO_IN_ROWS = SILO_ROWS - 2;
static const uint32_t SILO_FRAME_MS = 90;   // ~11 fps, estilo retro
static const int SILO_FILL_FRAMES = SILO_IN_ROWS * 3;
static const int SILO_HOLD_FRAMES = 10;

static bool vcProcessingSceneDrawn = false;
static uint32_t vcSiloLastFrameMs = 0;
static int vcSiloFrame = 0;

static bool vcIsProcessing() {
  if (appState != STATE_UPLOADING) {
    return false;
  }
  return uploadTaskRunning || statusText.startsWith("Enviando");
}

static void vcSiloCell(int col, int row, uint16_t color) {
  gfx->fillRect(SILO_IN_X + col * SILO_P, SILO_IN_Y + row * SILO_P, SILO_P, SILO_P, color);
}

static void vcDrawSiloInterior(int frame) {
  const int cycle = SILO_FILL_FRAMES + SILO_HOLD_FRAMES;
  const int f = frame % cycle;
  const int levelRows = (f >= SILO_FILL_FRAMES) ? SILO_IN_ROWS : (SILO_IN_ROWS * f) / SILO_FILL_FRAMES;
  const int emptyRows = SILO_IN_ROWS - levelRows;

  // Parte vacia
  if (emptyRows > 0) {
    gfx->fillRect(SILO_IN_X, SILO_IN_Y, SILO_IN_COLS * SILO_P, emptyRows * SILO_P, vcBlack());
  }
  // Pienso: fondo + granos oscuros en patron pixel fijo respecto al fondo
  if (levelRows > 0) {
    gfx->fillRect(SILO_IN_X, SILO_IN_Y + emptyRows * SILO_P, SILO_IN_COLS * SILO_P, levelRows * SILO_P, vcFeed());
    for (int r = emptyRows; r < SILO_IN_ROWS; r++) {
      const int fromBottom = SILO_IN_ROWS - 1 - r;
      for (int c = 0; c < SILO_IN_COLS; c++) {
        if (((fromBottom * 3) + c) % 5 == 0) {
          vcSiloCell(c, r, vcFeedDark());
        }
      }
    }
    // Montoncito en la superficie (pico central)
    if (emptyRows > 0) {
      for (int c = SILO_IN_COLS / 2 - 2; c < SILO_IN_COLS / 2 + 2; c++) {
        vcSiloCell(c, emptyRows - 1, vcFeed());
      }
    }
  }

  // Granos cayendo: bloques de una celda por el centro
  if (emptyRows > 3) {
    const int fallRows = emptyRows - 2;
    for (int k = 0; k < 4; k++) {
      const int r = (frame + k * 5) % fallRows;
      const int c = SILO_IN_COLS / 2 - 1 + ((k + frame / 2) % 2);
      vcSiloCell(c, r, vcFeed());
    }
  }
}

static void vcDrawProcessingScreen() {
  gfx->fillScreen(vcBlack());
  vcDrawTopBar(vcBlack());

  const int P = SILO_P;

  // Tejado escalonado: cada fila una celda mas estrecha por lado
  for (int i = 0; i < 7; i++) {
    const int cols = SILO_COLS + 2 - i * 2;
    const int x = SILO_CX - (cols * P) / 2;
    const int y = SILO_BODY_Y - (i + 1) * P;
    gfx->fillRect(x, y, cols * P, P, vcMetal());
    gfx->fillRect(x + (cols - 2) * P, y, 2 * P, P, vcMetalDark());   // sombra derecha
  }
  // Boca de carga
  gfx->fillRect(SILO_CX - P, SILO_BODY_Y - 9 * P, 2 * P, 2 * P, vcMetalDark());

  // Cuerpo: paredes de una celda, sombra a la derecha
  gfx->fillRect(SILO_BODY_X, SILO_BODY_Y, SILO_BODY_W, SILO_BODY_H, vcMetal());
  gfx->fillRect(SILO_BODY_X + SILO_BODY_W - P, SILO_BODY_Y, P, SILO_BODY_H, vcMetalDark());
  // Remaches en las paredes
  for (int r = 2; r < SILO_ROWS - 1; r += 4) {
    gfx->fillRect(SILO_BODY_X + 2, SILO_BODY_Y + r * P + 2, 2, 2, vcMetalDark());
  }

  // Escalera pixel a la derecha
  const int lx = SILO_BODY_X + SILO_BODY_W + P;
  gfx->fillRect(lx, SILO_BODY_Y, 2, SILO_BODY_H, vcMetalDark());
  gfx->fillRect(lx + 2 * P, SILO_BODY_Y, 2, SILO_BODY_H, vcMetalDark());
  for (int r = 1; r < SILO_ROWS; r += 3) {
    gfx->fillRect(lx, SILO_BODY_Y + r * P, 2 * P + 2, 2, vcMetalDark());
  }

  // Tolva escalonada
  const int hopperTop = SILO_BODY_Y + SILO_BODY_H;
  for (int i = 0; i < 4; i++) {
    const int cols = SILO_COLS - 2 - i * 4;
    const int x = SILO_CX - (cols * P) / 2;
    gfx->fillRect(x, hopperTop + i * P, cols * P, P, vcMetal());
    gfx->fillRect(x + (cols - 1) * P, hopperTop + i * P, P, P, vcMetalDark());
  }
  // Patas y suelo
  gfx->fillRect(SILO_BODY_X + P, hopperTop, P, 8 * P, vcMetalDark());
  gfx->fillRect(SILO_BODY_X + SILO_BODY_W - 2 * P, hopperTop, P, 8 * P, vcMetalDark());
  vcDottedLine(SILO_CX - 96, SILO_CX + 96, hopperTop + 8 * P, P / 2, vcLine());

  vcDrawSiloInterior(vcSiloFrame);

  vcCenteredText("Pensando...", 398, vcText(), 3);
  vcCenteredText("Llenando el silo", 436, vcMuted(), 2);

  vcProcessingSceneDrawn = true;
  vcSiloLastFrameMs = millis();
}

// Se llama en cada vuelta del bucle principal (via updateIdleClockDisplay).
// Devuelve true si la pantalla de procesando esta activa.
static bool vcServiceProcessingAnimation() {
  if (screenLocked || uiMode != UI_MODE_CHAT || reminderOverlay.visible || !vcIsProcessing()) {
    return false;
  }
  if (!vcProcessingSceneDrawn) {
    renderChatScreen();
    return true;
  }
  const uint32_t now = millis();
  if (now - vcSiloLastFrameMs < SILO_FRAME_MS) {
    return true;
  }
  vcSiloLastFrameMs = now;
  vcSiloFrame++;
  vcDrawSiloInterior(vcSiloFrame);
  return true;
}

// --- 7. Alarma de recordatorio a pantalla completa ----------------------------
static const char* const VC_SPRITE_BELL[] = {
  "......#......",
  ".....###.....",
  "....#####....",
  "...##+####...",
  "...#+#####...",
  "...#+#####...",
  "..#########..",
  "..#########..",
  ".###########.",
  "#############",
  ".............",
  ".....###.....",
  "......#......",
};

static void vcDrawReminderScreen() {
  const uint16_t bg = vcAmber();
  const uint16_t fg = vcAmberDark();
  gfx->fillScreen(bg);

  vcCenteredText("RECORDATORIO", 34, fg, 2);
  vcDottedLine(110, gfx->width() - 110, 56, 4, fg);

  const int cx = gfx->width() / 2;
  const int boxS = 108;
  gfx->fillRect(cx - boxS / 2, 72, boxS, boxS, vcBlack());
  const int s = 6;
  const int bw = vcSpriteCols(VC_SPRITE_BELL) * s;
  vcSprite(VC_SPRITE_BELL, 13, cx - bw / 2, 72 + (boxS - 13 * s) / 2, s, bg, vcText(), bg);

  // scheduledAt llega como "DD-MM-YYYY HH:MM"
  String timeText = "";
  const String sched = reminderOverlay.scheduledAt;
  if (sched.length() >= 5 && sched.charAt(sched.length() - 3) == ':') {
    timeText = sched.substring(sched.length() - 5);
  }
  if (timeText.length() == 0) {
    timeText = currentSpainTimeText();
  }
  vcCenteredText(timeText, 222, fg, 8);

  const int maxLines = 3;
  String lines[maxLines];
  const int lineCount = splitTextIntoLines(reminderOverlay.text, lines, maxLines, 14);
  if (lineCount <= 0) {
    vcCenteredText("Alarma", 310, fg, 3);
  } else {
    for (int i = 0; i < lineCount; i++) {
      vcCenteredText(lines[i], 300 + i * 32, fg, 3);
    }
  }

  vcDrawBottomPill("Pulsa PWR para cerrar", bg, vcBlack(), bg);
}

uint16_t uiColorBackground() { return vcBlack(); }
uint16_t uiColorHeader() { return vcBlack(); }
uint16_t uiColorPanel() { return vcSurface(); }
uint16_t uiColorUserBubble() { return vcGreenDark(); }
uint16_t uiColorReplyBubble() { return vcSurface2(); }
uint16_t uiColorBubbleShadow() { return vcBlack(); }
uint16_t uiColorAccentBlue() { return vcCyan(); }
uint16_t uiColorAccentPink() { return gfx->color565(236, 125, 255); }
uint16_t uiColorMutedText() { return vcMuted(); }

void drawChatBackdrop() {
  // Keep the conversation background flat.  The display renders many thin
  // horizontal primitives with visible banding, especially around bubbles.
  gfx->fillRect(
    0,
    CHAT_AREA_TOP,
    gfx->width(),
    gfx->height() - CHAT_AREA_TOP - CHAT_AREA_BOTTOM_MARGIN,
    uiColorBackground()
  );
}

int currentSpeakerVolume() {
  return speakerVolumePercent;
}

String singleLineStatus(const String& text) {
  String value = sanitizeDisplayText(text, false);
  value.replace("\r", " ");
  value.replace("\n", " / ");
  value.trim();
  return trimmedServerMessage(value, 40);
}

void configureSpainTime() {
  if (timeSyncConfigured) {
    return;
  }

  configTzTime(SPAIN_TZ, "pool.ntp.org", "time.google.com", "time.windows.com");
  timeSyncConfigured = true;
  lastRenderedClockMinute = -1;
  USBSerial.println("Hora NTP configurada (Espana)");
}

String currentSpainTimeText() {
  const time_t now = time(nullptr);
  if (now < 1700000000) {
    return "--:--";
  }

  struct tm timeInfo;
  localtime_r(&now, &timeInfo);

  char buffer[6];
  snprintf(buffer, sizeof(buffer), "%02d:%02d", timeInfo.tm_hour, timeInfo.tm_min);
  return String(buffer);
}

enum UiGlyphDecoration {
  UI_GLYPH_NONE,
  UI_GLYPH_ACUTE,
  UI_GLYPH_GRAVE,
  UI_GLYPH_CIRCUMFLEX,
  UI_GLYPH_DIAERESIS,
  UI_GLYPH_TILDE,
  UI_GLYPH_CEDILLA,
};

// The built-in Arduino_GFX font is reliable on this display, but only contains
// ASCII. Keep using it and compose the few Spanish/Catalan marks it lacks.
static int uiNativeTextSize = 1;
static uint16_t uiNativeTextColor = RGB565_WHITE;

bool resolveLatin1Letter(uint8_t value, char& base, UiGlyphDecoration& decoration) {
  decoration = UI_GLYPH_NONE;

  switch (value) {
    case 0x80: base = 'A'; decoration = UI_GLYPH_GRAVE; return true;      // A grave
    case 0x81: base = 'A'; decoration = UI_GLYPH_ACUTE; return true;     // A acute
    case 0x82: base = 'A'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x83: base = 'A'; decoration = UI_GLYPH_TILDE; return true;
    case 0x84: base = 'A'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x87: base = 'C'; decoration = UI_GLYPH_CEDILLA; return true;
    case 0x88: base = 'E'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x89: base = 'E'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x8A: base = 'E'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x8B: base = 'E'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x8C: base = 'I'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x8D: base = 'I'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x8E: base = 'I'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x8F: base = 'I'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x91: base = 'N'; decoration = UI_GLYPH_TILDE; return true;
    case 0x92: base = 'O'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x93: base = 'O'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x94: base = 'O'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x95: base = 'O'; decoration = UI_GLYPH_TILDE; return true;
    case 0x96: base = 'O'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0x99: base = 'U'; decoration = UI_GLYPH_GRAVE; return true;
    case 0x9A: base = 'U'; decoration = UI_GLYPH_ACUTE; return true;
    case 0x9B: base = 'U'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0x9C: base = 'U'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xA0: base = 'a'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xA1: base = 'a'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xA2: base = 'a'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xA3: base = 'a'; decoration = UI_GLYPH_TILDE; return true;
    case 0xA4: base = 'a'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xA7: base = 'c'; decoration = UI_GLYPH_CEDILLA; return true;
    case 0xA8: base = 'e'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xA9: base = 'e'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xAA: base = 'e'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xAB: base = 'e'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xAC: base = 'i'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xAD: base = 'i'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xAE: base = 'i'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xAF: base = 'i'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xB1: base = 'n'; decoration = UI_GLYPH_TILDE; return true;
    case 0xB2: base = 'o'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xB3: base = 'o'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xB4: base = 'o'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xB5: base = 'o'; decoration = UI_GLYPH_TILDE; return true;
    case 0xB6: base = 'o'; decoration = UI_GLYPH_DIAERESIS; return true;
    case 0xB9: base = 'u'; decoration = UI_GLYPH_GRAVE; return true;
    case 0xBA: base = 'u'; decoration = UI_GLYPH_ACUTE; return true;
    case 0xBB: base = 'u'; decoration = UI_GLYPH_CIRCUMFLEX; return true;
    case 0xBC: base = 'u'; decoration = UI_GLYPH_DIAERESIS; return true;
    default: return false;
  }
}

String sanitizeDisplayText(const String& input, bool keepLineBreaks) {
  String output = "";
  output.reserve(input.length());

  for (size_t i = 0; i < input.length(); i++) {
    const uint8_t c = (uint8_t)input[i];

    if (c == '\r') {
      continue;
    }

    if (c == '\n') {
      output += keepLineBreaks ? '\n' : ' ';
      continue;
    }

    if (c == '\t') {
      output += ' ';
      continue;
    }

    if (c < 0x80) {
      if (isprint(c) || c == ' ') {
        output += (char)c;
      }
      continue;
    }

    if (c == 0xC3 && (i + 1) < input.length()) {
      char base = '\0';
      UiGlyphDecoration decoration = UI_GLYPH_NONE;
      if (resolveLatin1Letter((uint8_t)input[i + 1], base, decoration)) {
        output += (char)c;
        output += input[i + 1];
        i++;
        continue;
      }
    }

    if (c == 0xC2 && (i + 1) < input.length()) {
      const uint8_t next = (uint8_t)input[i + 1];
      if (next == 0xBF || next == 0xA1 || next == 0xB7) {
        output += (char)c;
        output += input[i + 1];
        i++;
        continue;
      }
      if (next == 0xAC) {
        output += ' ';
        i++;
        continue;
      }
    }

    if (c == 0xE2 && (i + 2) < input.length()) {
      const uint8_t next1 = (uint8_t)input[i + 1];
      const uint8_t next2 = (uint8_t)input[i + 2];
      if (next1 == 0x80) {
        switch (next2) {
          case 0x93:
          case 0x94:
          case 0xA2:
            output += '-';
            i += 2;
            continue;
          case 0x98:
          case 0x99:
            output += '\'';
            i += 2;
            continue;
          case 0x9C:
          case 0x9D:
            output += '"';
            i += 2;
            continue;
          case 0xA6:
            output += "...";
            i += 2;
            continue;
          default:
            break;
        }
      }
    }

    output += '?';
  }

  output.replace("  ", " ");
  return output;
}

String asciiTextForNativeFont(const String& input) {
  String output = "";
  output.reserve(input.length());

  for (size_t i = 0; i < input.length(); i++) {
    const uint8_t c = (uint8_t)input[i];
    if (c < 0x80) {
      output += (char)c;
      continue;
    }

    if (c == 0xC3 && (i + 1) < input.length()) {
      char base = '\0';
      UiGlyphDecoration decoration = UI_GLYPH_NONE;
      if (resolveLatin1Letter((uint8_t)input[i + 1], base, decoration)) {
        output += base;
      } else {
        output += '?';
      }
      i++;
      continue;
    }

    if (c == 0xC2 && (i + 1) < input.length()) {
      const uint8_t next = (uint8_t)input[++i];
      output += (next == 0xB7) ? '.' : ((next == 0xBF) ? '?' : ((next == 0xA1) ? '!' : '?'));
      continue;
    }

    if (c == 0xE2 && (i + 2) < input.length()) {
      const uint8_t next1 = (uint8_t)input[++i];
      const uint8_t next2 = (uint8_t)input[++i];
      if (next1 == 0x80 && next2 == 0xA6) {
        output += "...";
      } else if (next1 == 0x80 && (next2 == 0x93 || next2 == 0x94 || next2 == 0xA2)) {
        output += '-';
      } else if (next1 == 0x80 && (next2 == 0x98 || next2 == 0x99)) {
        output += '\'';
      } else {
        output += '?';
      }
      continue;
    }

    output += '?';
  }

  return output;
}

void drawUiTextPixel(int x, int y) {
  gfx->fillRect(x, y, uiNativeTextSize, uiNativeTextSize, uiNativeTextColor);
}

void drawUiGlyphDecoration(int x, int y, UiGlyphDecoration decoration) {
  const int scale = uiNativeTextSize;

  switch (decoration) {
    case UI_GLYPH_ACUTE:
      drawUiTextPixel(x + (4 * scale), y);
      drawUiTextPixel(x + (3 * scale), y + scale);
      break;
    case UI_GLYPH_GRAVE:
      drawUiTextPixel(x + (2 * scale), y);
      drawUiTextPixel(x + (3 * scale), y + scale);
      break;
    case UI_GLYPH_CIRCUMFLEX:
      drawUiTextPixel(x + (2 * scale), y);
      drawUiTextPixel(x + scale, y + scale);
      drawUiTextPixel(x + (3 * scale), y + scale);
      break;
    case UI_GLYPH_DIAERESIS:
      drawUiTextPixel(x + scale, y);
      drawUiTextPixel(x + (4 * scale), y);
      break;
    case UI_GLYPH_TILDE:
      drawUiTextPixel(x + scale, y + scale);
      drawUiTextPixel(x + (2 * scale), y);
      drawUiTextPixel(x + (3 * scale), y);
      drawUiTextPixel(x + (4 * scale), y + scale);
      break;
    case UI_GLYPH_CEDILLA:
      drawUiTextPixel(x + (2 * scale), y + (7 * scale));
      drawUiTextPixel(x + (3 * scale), y + (8 * scale));
      break;
    case UI_GLYPH_NONE:
      break;
  }
}

void writeUiBitmapGlyph(const uint8_t rows[7]) {
  const int x = gfx->getCursorX();
  const int y = gfx->getCursorY();
  const int scale = uiNativeTextSize;

  // A space advances by the exact width of the native fixed-width font.
  gfx->write((uint8_t)' ');
  for (int row = 0; row < 7; row++) {
    for (int column = 0; column < 5; column++) {
      if ((rows[row] & (1 << (4 - column))) != 0) {
        drawUiTextPixel(x + (column * scale), y + (row * scale));
      }
    }
  }
}

void printUiText(const String& text) {
  const String safeText = sanitizeDisplayText(text, true);

  for (size_t i = 0; i < safeText.length(); i++) {
    const uint8_t value = (uint8_t)safeText[i];
    if (value < 0x80) {
      gfx->write(value);
      continue;
    }

    if (value == 0xC3 && (i + 1) < safeText.length()) {
      char base = '\0';
      UiGlyphDecoration decoration = UI_GLYPH_NONE;
      if (resolveLatin1Letter((uint8_t)safeText[i + 1], base, decoration)) {
        const int x = gfx->getCursorX();
        const int y = gfx->getCursorY();
        gfx->write((uint8_t)base);
        drawUiGlyphDecoration(x, y, decoration);
        i++;
        continue;
      }
    }

    if (value == 0xC2 && (i + 1) < safeText.length()) {
      const uint8_t next = (uint8_t)safeText[i + 1];
      if (next == 0xBF) {
        // 180-degree rotation of the native 5x7 '?' glyph, used for Spanish '\xC2\xBF'.
        const uint8_t invertedQuestion[7] = {0x04, 0x00, 0x04, 0x0C, 0x10, 0x11, 0x0E};
        writeUiBitmapGlyph(invertedQuestion);
        i++;
        continue;
      }
      if (next == 0xA1) {
        const uint8_t invertedExclamation[7] = {0x04, 0x00, 0x04, 0x04, 0x04, 0x04, 0x04};
        writeUiBitmapGlyph(invertedExclamation);
        i++;
        continue;
      }
      if (next == 0xB7) {
        const uint8_t middleDot[7] = {0x00, 0x00, 0x00, 0x04, 0x00, 0x00, 0x00};
        writeUiBitmapGlyph(middleDot);
        i++;
        continue;
      }
    }

    gfx->write((uint8_t)'?');
  }
}

String formatReminderScheduleText(const String& rawValue) {
  String value = rawValue;
  value.trim();
  if (value.length() == 0) {
    return "";
  }

  if (value.length() >= 16 && value.charAt(4) == '-' && value.charAt(7) == '-') {
    const String year = value.substring(0, 4);
    const String month = value.substring(5, 7);
    const String day = value.substring(8, 10);

    int timeStart = value.indexOf('T');
    if (timeStart < 0) {
      timeStart = value.indexOf(' ');
    }

    if (timeStart >= 0 && (timeStart + 6) <= value.length()) {
      const String hour = value.substring(timeStart + 1, timeStart + 3);
      const String minute = value.substring(timeStart + 4, timeStart + 6);
      return day + "-" + month + "-" + year + " " + hour + ":" + minute;
    }

    return day + "-" + month + "-" + year;
  }

  return sanitizeDisplayText(value, false);
}

int utf8VisibleLength(const String& value) {
  int length = 0;
  for (size_t i = 0; i < value.length(); i++) {
    const uint8_t c = (uint8_t)value[i];
    if ((c & 0xC0) != 0x80) {
      length++;
    }
  }
  return length;
}

int utf8SafePrefixLength(const String& value, int maxChars) {
  if (maxChars <= 0) {
    return 0;
  }

  int visibleChars = 0;
  int index = 0;
  while (index < (int)value.length() && visibleChars < maxChars) {
    const uint8_t c = (uint8_t)value[index];
    int step = 1;
    if ((c & 0xE0) == 0xC0) {
      step = 2;
    } else if ((c & 0xF0) == 0xE0) {
      step = 3;
    } else if ((c & 0xF8) == 0xF0) {
      step = 4;
    }

    if ((index + step) > (int)value.length()) {
      break;
    }

    index += step;
    visibleChars++;
  }

  return index;
}

void drawBatteryIndicator() {
  if (gfx == nullptr) {
    return;
  }

  String batteryLabel = "--%";
  if (batteryPercent >= 0) {
    batteryLabel = String(batteryPercent) + "%";
  }

  uint16_t fillColor = vcGreen();
  if (batteryPercent >= 0 && batteryPercent <= 20) {
    fillColor = vcRed();
  } else if (batteryPercent >= 0 && batteryPercent <= 50) {
    fillColor = vcAmber();
  } else if (batteryPercent < 0 && batteryUsbPresent) {
    fillColor = vcCyan();
  }

  // Barra de estado centrada: [wifi] HH:MM  82% [bateria]
  // Se dibuja en el centro porque las esquinas de la pantalla son curvas.
  if (batteryCharging) {
    batteryLabel += "+";
  }
  const String timeText = currentSpainTimeText();
  const int wifiW = 13;
  const int timeW = vcTextWidth(timeText, 2);
  const int labelW = vcTextWidth(batteryLabel, 2);
  const int iconW = 22;
  const int iconH = 12;
  const int capW = 2;
  const int totalW = wifiW + 8 + timeW + 16 + labelW + 6 + iconW + capW;
  int x = (gfx->width() - totalW) / 2;

  // La alarma ocupa toda la pantalla: no pintar la barra encima.
  if (uiMode == UI_MODE_CHAT && reminderOverlay.visible) {
    return;
  }
  gfx->fillRect(48, 0, gfx->width() - 96, 21, vcBlack());

  vcDrawWifiIcon(x, 18, WiFi.status() == WL_CONNECTED);
  x += wifiW + 8;

  useUiTextStyle(vcText(), vcBlack());
  gfx->setCursor(x, 3);
  printUiText(timeText);
  x += timeW + 16;

  useUiTextStyle(vcMuted(), vcBlack());
  gfx->setCursor(x, 3);
  printUiText(batteryLabel);
  x += labelW + 6;

  const int iconX = x;
  const int iconY = 5;
  gfx->fillRect(iconX, iconY, iconW, 2, vcText());
  gfx->fillRect(iconX, iconY + iconH - 2, iconW, 2, vcText());
  gfx->fillRect(iconX, iconY, 2, iconH, vcText());
  gfx->fillRect(iconX + iconW - 2, iconY, 2, iconH, vcText());
  gfx->fillRect(iconX + iconW, iconY + 4, capW, iconH - 8, vcText());

  int segments = 0;
  if (batteryPercent >= 0) {
    segments = (constrain(batteryPercent, 0, 100) + 24) / 25;
  } else if (batteryUsbPresent) {
    segments = 1;
  }
  for (int i = 0; i < segments; i++) {
    gfx->fillRect(iconX + 3 + i * 4, iconY + 3, 3, iconH - 6, fillColor);
  }
}

void drawCenteredLine(const String& text, int centerY, uint16_t color, int textSize) {
  gfx->setFont((const GFXfont *)nullptr);
  gfx->setTextSize(textSize);
  gfx->setTextColor(color);
  gfx->setTextWrap(false);
  uiNativeTextSize = textSize;
  uiNativeTextColor = color;

  int16_t x1, y1;
  uint16_t w, h;
  const String measurementText = asciiTextForNativeFont(text);
  gfx->getTextBounds(measurementText, 0, 0, &x1, &y1, &w, &h);

  int x = (gfx->width() - w) / 2;
  if (x < 28) {
    x = 28;
  }

  gfx->setCursor(x, centerY);
  printUiText(text);
}



void useDefaultTextStyle() {
  gfx->setFont((const GFXfont *)nullptr);
  gfx->setTextSize(1);
  gfx->setTextWrap(false);
  gfx->setTextColor(RGB565_WHITE);
  uiNativeTextSize = 1;
  uiNativeTextColor = RGB565_WHITE;
}

void useUiTextStyle(uint16_t color, int32_t bgColor) {
  gfx->setFont((const GFXfont *)nullptr);
  gfx->setTextSize(2);
  gfx->setTextWrap(false);
  if (bgColor >= 0) {
    gfx->setTextColor(color, (uint16_t)bgColor);
  } else {
    gfx->setTextColor(color);
  }
  uiNativeTextSize = 2;
  uiNativeTextColor = color;
}

void useChatTextStyle(uint16_t color, int32_t bgColor) {
  useUiTextStyle(color, bgColor);
  gfx->setTextSize(CHAT_TEXT_SIZE);
  uiNativeTextSize = CHAT_TEXT_SIZE;
}

int splitTextIntoLines(const String& msg, String lines[], int maxLines, int maxCharsPerLine) {
  int lineCount = 0;
  String current = "";
  String word = "";

  for (size_t i = 0; i < msg.length();) {
    const uint8_t c = (uint8_t)msg[i];

    if (c == ' ' || c == '\n') {
      while (utf8VisibleLength(word) > maxCharsPerLine && lineCount < maxLines) {
        if (current.length() > 0) {
          lines[lineCount++] = current;
          current = "";
          if (lineCount >= maxLines) {
            return lineCount;
          }
        }
        const int prefixLength = utf8SafePrefixLength(word, maxCharsPerLine);
        lines[lineCount++] = word.substring(0, prefixLength);
        word.remove(0, prefixLength);
      }

      if (current.length() == 0) {
        current = word;
      } else if ((utf8VisibleLength(current) + 1 + utf8VisibleLength(word)) <= maxCharsPerLine) {
        current += " " + word;
      } else {
        if (lineCount < maxLines) {
          lines[lineCount++] = current;
        }
        current = word;
      }
      word = "";

      if (c == '\n') {
        if (current.length() > 0 && lineCount < maxLines) {
          lines[lineCount++] = current;
          current = "";
        }
      }
      i++;
    } else {
      int characterLength = 1;
      if ((c & 0xE0) == 0xC0) {
        characterLength = 2;
      } else if ((c & 0xF0) == 0xE0) {
        characterLength = 3;
      } else if ((c & 0xF8) == 0xF0) {
        characterLength = 4;
      }

      if ((i + characterLength) > msg.length()) {
        characterLength = 1;
      }
      word += msg.substring(i, i + characterLength);
      i += characterLength;
    }
  }

  if (word.length() > 0) {
    while (word.length() > maxCharsPerLine && lineCount < maxLines) {
      if (current.length() > 0) {
        lines[lineCount++] = current;
        current = "";
        if (lineCount >= maxLines) {
          return lineCount;
        }
      }
      lines[lineCount++] = word.substring(0, maxCharsPerLine);
      word.remove(0, maxCharsPerLine);
    }

    if (current.length() == 0) {
      current = word;
    } else if ((int)(current.length() + 1 + word.length()) <= maxCharsPerLine) {
      current += " " + word;
    } else {
      if (lineCount < maxLines) {
        lines[lineCount++] = current;
      }
      current = word;
    }
  }

  if (current.length() > 0 && lineCount < maxLines) {
    lines[lineCount++] = current;
  }

  return lineCount;
}

void showMessage(const String& msg, uint16_t color, int textSize) {
  gfx->fillScreen(RGB565_BLACK);

  const int maxLines = 6;
  String lines[maxLines];
  const int maxCharsPerLine = (textSize >= 3) ? 12 : 18;
  const String safeMessage = sanitizeDisplayText(msg, true);
  const int lineCount = splitTextIntoLines(safeMessage, lines, maxLines, maxCharsPerLine);
  const int lineHeight = 22 * textSize;
  const int totalHeight = lineCount * lineHeight;
  int startY = (gfx->height() - totalHeight) / 2;

  if (startY < 50) {
    startY = 50;
  }

  for (int i = 0; i < lineCount; i++) {
    const int y = startY + i * lineHeight;
    drawCenteredLine(lines[i], y, color, textSize);
  }

  drawBatteryIndicator();
}

void addChatMessage(const String& text, bool fromUser) {
  String message = sanitizeDisplayText(text, true);
  message.trim();
  if (message.length() == 0) {
    return;
  }

  if (chatHistoryCount >= CHAT_HISTORY_MAX) {
    for (int i = 1; i < CHAT_HISTORY_MAX; i++) {
      chatHistory[i - 1] = chatHistory[i];
    }
    chatHistoryCount = CHAT_HISTORY_MAX - 1;
  }

  chatHistory[chatHistoryCount].text = message;
  chatHistory[chatHistoryCount].fromUser = fromUser;
  chatHistoryCount++;
  chatScrollOffset = 0;
  saveChatHistory();
}

String encodeChatText(const String& value) {
  String encoded = "";
  encoded.reserve(value.length() + 8);

  for (size_t i = 0; i < value.length(); i++) {
    const char c = value[i];
    if (c == '\\') {
      encoded += "\\\\";
    } else if (c == '\n') {
      encoded += "\\n";
    } else if (c == '\r') {
      encoded += "\\r";
    } else if (c == '\t') {
      encoded += "\\t";
    } else {
      encoded += c;
    }
  }

  return encoded;
}

String decodeChatText(const String& value) {
  String decoded = "";
  decoded.reserve(value.length());

  for (size_t i = 0; i < value.length(); i++) {
    const char c = value[i];
    if (c == '\\' && (i + 1) < value.length()) {
      const char next = value[i + 1];
      if (next == 'n') {
        decoded += '\n';
        i++;
        continue;
      }
      if (next == 'r') {
        decoded += '\r';
        i++;
        continue;
      }
      if (next == 't') {
        decoded += '\t';
        i++;
        continue;
      }
      if (next == '\\') {
        decoded += '\\';
        i++;
        continue;
      }
    }
    decoded += c;
  }

  return decoded;
}

void saveChatHistory() {
  String serialized = "";

  for (int i = 0; i < chatHistoryCount; i++) {
    serialized += (chatHistory[i].fromUser ? 'U' : 'A');
    serialized += '\t';
    serialized += encodeChatText(chatHistory[i].text);
    serialized += '\n';
  }

  preferences.begin(CHAT_PREF_NAMESPACE, false);
  preferences.putString(CHAT_PREF_KEY, serialized);
  preferences.end();
}

void loadChatHistory() {
  chatHistoryCount = 0;
  chatScrollOffset = 0;

  preferences.begin(CHAT_PREF_NAMESPACE, true);
  String serialized = preferences.getString(CHAT_PREF_KEY, "");
  preferences.end();

  if (serialized.length() == 0) {
    return;
  }

  int start = 0;
  while (start < serialized.length() && chatHistoryCount < CHAT_HISTORY_MAX) {
    int end = serialized.indexOf('\n', start);
    if (end < 0) {
      end = serialized.length();
    }

    String line = serialized.substring(start, end);
    if (line.length() >= 3 && line[1] == '\t') {
      chatHistory[chatHistoryCount].fromUser = (line[0] == 'U');
      chatHistory[chatHistoryCount].text = decodeChatText(line.substring(2));
      chatHistoryCount++;
    }

    start = end + 1;
  }
}

void clearChatHistory() {
  chatHistoryCount = 0;
  chatScrollOffset = 0;

  preferences.begin(CHAT_PREF_NAMESPACE, false);
  preferences.remove(CHAT_PREF_KEY);
  preferences.end();

  USBSerial.println("Historial de chat eliminado");
  setStatusMessage("Historial eliminado", RGB565_GREEN);
}

int chatMaxCharsPerLine() {
  const int characterWidth = 6 * CHAT_TEXT_SIZE;
  const int maxBubbleWidth = (gfx->width() * 82) / 100;
  const int contentWidth = max(1, maxBubbleWidth - (CHAT_BUBBLE_TEXT_PADDING_X * 2));
  const int widthLimitedCharacters = max(1, contentWidth / characterWidth);
  return min(CHAT_BUBBLE_MAX_CHARS, widthLimitedCharacters);
}

int chatBubbleHeightForMessage(int messageIndex) {
  if (messageIndex < 0 || messageIndex >= chatHistoryCount) {
    return 0;
  }

  String body;
  const int kind = chatHistory[messageIndex].fromUser ? VC_MSG_NORMAL : vcMessageKind(chatHistory[messageIndex].text, &body);
  if (kind == VC_MSG_NORMAL) {
    body = chatHistory[messageIndex].text;
  }

  String lines[CHAT_SPLIT_MAX_LINES];
  const int lineCount = splitTextIntoLines(body, lines, CHAT_SPLIT_MAX_LINES, chatMaxCharsPerLine());
  if (lineCount <= 0) {
    return 0;
  }

  const int labelRow = (kind != VC_MSG_NORMAL) ? CHAT_LINE_HEIGHT : 0;
  return (lineCount * CHAT_LINE_HEIGHT) + CHAT_BUBBLE_PADDING_Y + labelRow;
}

int chatBubbleWidthForLines(const String lines[], int lineCount) {
  int longestLine = 0;
  for (int index = 0; index < lineCount; index++) {
    longestLine = max(longestLine, utf8VisibleLength(lines[index]));
  }

  const int contentWidth = longestLine * 6 * CHAT_TEXT_SIZE;
  const int maxBubbleWidth = (gfx->width() * 82) / 100;
  const int minBubbleWidth = min(150, maxBubbleWidth);
  const int paddedWidth = contentWidth + (CHAT_BUBBLE_TEXT_PADDING_X * 2);
  return constrain(paddedWidth, minBubbleWidth, maxBubbleWidth);
}

void fillChatBubbleClipped(
  int bubbleX,
  int bubbleY,
  int bubbleWidth,
  int bubbleBottom,
  int visibleTop,
  int visibleBottom,
  int cornerRadius,
  uint16_t color
) {
  // Pixel art: burbujas rectas, basta con recortar a la zona visible.
  (void)bubbleY;
  (void)bubbleBottom;
  (void)cornerRadius;
  if (visibleBottom > visibleTop) {
    gfx->fillRect(bubbleX, visibleTop, bubbleWidth, visibleBottom - visibleTop, color);
  }
}

int totalChatContentHeight() {
  int totalHeight = 0;
  for (int index = 0; index < chatHistoryCount; index++) {
    const int bubbleHeight = chatBubbleHeightForMessage(index);
    if (bubbleHeight <= 0) {
      continue;
    }

    if (totalHeight > 0) {
      totalHeight += 12;
    }
    totalHeight += bubbleHeight;
  }
  return totalHeight;
}

void clampChatScrollOffset() {
  const int visibleHeight = (gfx->height() - CHAT_AREA_BOTTOM_MARGIN) - CHAT_AREA_TOP;
  const int maxOffset = max(0, totalChatContentHeight() - visibleHeight);
  if (chatScrollOffset < 0) {
    chatScrollOffset = 0;
  } else if (chatScrollOffset > maxOffset) {
    chatScrollOffset = maxOffset;
  }
}

void scrollChatHistoryPage() {
  scrollChatBy(CHAT_SCROLL_STEP_PX);
}

void scrollChatBy(int delta) {
  if (chatHistoryCount <= 0) {
    setStatusMessage("No hay historial", RGB565_YELLOW);
    return;
  }

  const int previousOffset = chatScrollOffset;
  chatScrollOffset += delta;
  clampChatScrollOffset();

  if (chatScrollOffset == previousOffset) {
    if (chatScrollOffset == 0) {
      setStatusMessage("Chat actual", RGB565_GREEN);
    } else {
      setStatusMessage("Fin historial", RGB565_YELLOW);
    }
    return;
  }

  if (chatScrollOffset == 0) {
    setStatusMessage("Chat actual", RGB565_GREEN);
  } else if (delta > 0) {
    setStatusMessage("Historial anterior", RGB565_CYAN);
  } else {
    setStatusMessage("Historial reciente", RGB565_CYAN);
  }
}

void drawStatusBar() {
  gfx->fillRect(0, gfx->height() - CHAT_AREA_BOTTOM_MARGIN, gfx->width(), CHAT_AREA_BOTTOM_MARGIN, vcBlack());
  if (statusText.length() > 0) {
    vcDrawBottomPill(statusText, vcMapStatusColor(statusColor), vcSurface(), vcText());
  } else {
    vcDrawBottomPill("Pulsa BOOT y habla", vcGreen(), vcSurface(), vcText());
  }
}

void drawReminderOverlay() {
  if (!reminderOverlay.visible || gfx == nullptr) {
    return;
  }
  vcDrawReminderScreen();
}

void updateIdleClockDisplay() {
  // Animacion del silo mientras Brain procesa el audio (no bloquea nada).
  if (vcServiceProcessingAnimation()) {
    return;
  }

  if (screenLocked || appState != STATE_IDLE || statusText.length() > 0) {
    return;
  }

  const time_t now = time(nullptr);
  if (now < 1700000000) {
    return;
  }

  struct tm timeInfo;
  localtime_r(&now, &timeInfo);
  if (timeInfo.tm_min == lastRenderedClockMinute) {
    return;
  }

  lastRenderedClockMinute = timeInfo.tm_min;
  renderChatScreen();
}

void drawChatMessages() {
  const int viewportTop = CHAT_AREA_TOP;
  const int viewportBottom = gfx->height() - CHAT_AREA_BOTTOM_MARGIN;
  const int maxCharsPerLine = chatMaxCharsPerLine();
  int cursorBottom = viewportBottom + chatScrollOffset;

  for (int index = chatHistoryCount - 1; index >= 0; index--) {
    const bool fromUser = chatHistory[index].fromUser;
    String body;
    const int kind = fromUser ? VC_MSG_NORMAL : vcMessageKind(chatHistory[index].text, &body);
    if (kind == VC_MSG_NORMAL) {
      body = chatHistory[index].text;
    }

    String lines[CHAT_SPLIT_MAX_LINES];
    const int lineCount = splitTextIntoLines(body, lines, CHAT_SPLIT_MAX_LINES, maxCharsPerLine);
    if (lineCount <= 0) {
      continue;
    }

    const int labelRow = (kind != VC_MSG_NORMAL) ? CHAT_LINE_HEIGHT : 0;
    int bubbleWidth = chatBubbleWidthForLines(lines, lineCount);
    if (kind != VC_MSG_NORMAL) {
      const int labelWidth = vcTextWidth(vcKindLabel(kind), 2) + 22 + (CHAT_BUBBLE_TEXT_PADDING_X * 2);
      bubbleWidth = max(bubbleWidth, min(labelWidth, (gfx->width() * 82) / 100));
    }
    const int bubbleX = fromUser
      ? gfx->width() - CHAT_BUBBLE_SIDE_MARGIN - bubbleWidth
      : CHAT_BUBBLE_SIDE_MARGIN;
    const int bubbleHeight = (lineCount * CHAT_LINE_HEIGHT) + CHAT_BUBBLE_PADDING_Y + labelRow;
    const int bubbleY = cursorBottom - bubbleHeight;
    const int bubbleBottom = cursorBottom;

    if (bubbleBottom < viewportTop) {
      break;
    }

    if (bubbleY > viewportBottom) {
      cursorBottom = bubbleY - 12;
      continue;
    }

    const int visibleTop = max(bubbleY, viewportTop);
    const int visibleBottom = min(bubbleBottom, viewportBottom);
    const uint16_t bubbleColor = fromUser ? uiColorUserBubble() : vcKindBubble(kind);

    fillChatBubbleClipped(
      bubbleX,
      bubbleY,
      bubbleWidth,
      bubbleBottom,
      visibleTop,
      visibleBottom,
      VC_BUBBLE_RADIUS,
      bubbleColor
    );

    if (kind != VC_MSG_NORMAL) {
      const uint16_t accent = vcKindAccent(kind);
      // Franja de color a la izquierda
      const int stripeTop = max(bubbleY + 10, visibleTop);
      const int stripeBottom = min(bubbleBottom - 10, visibleBottom);
      if (stripeBottom > stripeTop) {
        gfx->fillRect(bubbleX + 6, stripeTop, 4, stripeBottom - stripeTop, accent);
      }
      // Etiqueta: punto + texto
      const int labelY = bubbleY + 18;
      if (labelY >= viewportTop && labelY + 16 <= viewportBottom) {
        gfx->fillRect(bubbleX + CHAT_BUBBLE_TEXT_PADDING_X, labelY + 3, 10, 10, accent);
        useUiTextStyle(accent, bubbleColor);
        gfx->setCursor(bubbleX + CHAT_BUBBLE_TEXT_PADDING_X + 16, labelY);
        printUiText(vcKindLabel(kind));
      }
    }

    useChatTextStyle(vcText(), bubbleColor);
    for (int lineIndex = 0; lineIndex < lineCount; lineIndex++) {
      const int textX = bubbleX + CHAT_BUBBLE_TEXT_PADDING_X;
      const int textY = bubbleY + 20 + labelRow + (lineIndex * CHAT_LINE_HEIGHT);
      const int textBottom = textY + (8 * CHAT_TEXT_SIZE);
      if (textY >= viewportTop && textBottom <= viewportBottom) {
        gfx->setCursor(textX, textY);
        printUiText(lines[lineIndex]);
      }
    }

    cursorBottom = bubbleY - 12;
  }
}

void renderChatScreen() {
  if (screenLocked || uiMode != UI_MODE_CHAT) {
    return;
  }

  vcProcessingSceneDrawn = false;

  // 7. Alarma de recordatorio: ocupa toda la pantalla
  if (reminderOverlay.visible) {
    vcDrawReminderScreen();
    return;
  }

  // 2. Grabando
  if (appState == STATE_RECORDING) {
    vcDrawListeningScreen();
    return;
  }

  // 3. Esperando respuesta de Brain: silo llenandose
  if (vcIsProcessing()) {
    vcDrawProcessingScreen();
    return;
  }

  // 1. Reposo sin conversacion: reloj grande
  if (chatHistoryCount == 0) {
    vcDrawIdleClockScreen();
    return;
  }

  // 4. Conversacion
  gfx->fillScreen(uiColorBackground());
  drawChatBackdrop();
  drawChatMessages();
  vcDrawTopBar(vcBlack());
  drawStatusBar();
}

void setStatusMessage(const String& text, uint16_t color) {
  statusText = sanitizeDisplayText(text, false);
  statusColor = color;
  if (uiMode == UI_MODE_CHAT) {
    renderChatScreen();
  }
}

void showIdlePrompt() {
  statusText = "";
  statusColor = RGB565_CYAN;
  lastRenderedClockMinute = -1;
  renderChatScreen();
  return;
}

String maskedPassword(const String& value) {
  String masked = "";
  masked.reserve(value.length());
  for (size_t i = 0; i < value.length(); i++) {
    masked += '*';
  }
  return masked;
}

void loadWiFiCredentials() {
  const String firmwareSignature = ESP.getSketchMD5();

  preferences.begin(WIFI_PREF_NAMESPACE, false);
  const String savedFirmwareSignature = preferences.getString(WIFI_PREF_FIRMWARE_KEY, "");
  if (firmwareSignature.length() > 0 && firmwareSignature != savedFirmwareSignature) {
    // A newly uploaded sketch must use the Wi-Fi values compiled into it.
    preferences.putString(WIFI_PREF_SSID_KEY, DEFAULT_WIFI_SSID);
    preferences.putString(WIFI_PREF_PASS_KEY, DEFAULT_WIFI_PASS);
    preferences.putString(WIFI_PREF_FIRMWARE_KEY, firmwareSignature);
    USBSerial.println("Firmware nuevo: WiFi actualizada desde el sketch");
  }

  configuredWifiSsid = preferences.getString(WIFI_PREF_SSID_KEY, "");
  configuredWifiPass = preferences.getString(WIFI_PREF_PASS_KEY, "");
  preferences.end();

  configuredWifiSsid.trim();

  if (configuredWifiSsid.length() == 0) {
    configuredWifiSsid = DEFAULT_WIFI_SSID;
    configuredWifiPass = DEFAULT_WIFI_PASS;
  }
}

void saveWiFiCredentials(const String& ssid, const String& password) {
  configuredWifiSsid = ssid;
  configuredWifiPass = password;
  preferences.begin(WIFI_PREF_NAMESPACE, false);
  preferences.putString(WIFI_PREF_SSID_KEY, configuredWifiSsid);
  preferences.putString(WIFI_PREF_PASS_KEY, configuredWifiPass);
  preferences.end();
}

void scanWiFiNetworks() {
  wifiNetworkCount = 0;
  WiFi.mode(WIFI_STA);
  WiFi.disconnect(false, false);
  delay(60);

  wifiStatusMessage = "Escaneando WiFi...";
  const int found = WiFi.scanNetworks(false, true);
  USBSerial.print("WiFi scan found: ");
  USBSerial.println(found);

  for (int i = 0; i < found && wifiNetworkCount < WIFI_SCAN_MAX_RESULTS; i++) {
    const String ssid = WiFi.SSID(i);
    if (ssid.length() == 0) {
      continue;
    }

    bool duplicate = false;
    for (int j = 0; j < wifiNetworkCount; j++) {
      if (wifiNetworkSsids[j] == ssid) {
        duplicate = true;
        break;
      }
    }
    if (duplicate) {
      continue;
    }

    wifiNetworkSsids[wifiNetworkCount] = ssid;
    wifiNetworkRssi[wifiNetworkCount] = WiFi.RSSI(i);
    wifiNetworkCount++;
  }
  WiFi.scanDelete();

  wifiSelectedNetworkIndex = -1;
  for (int i = 0; i < wifiNetworkCount; i++) {
    if (wifiNetworkSsids[i] == configuredWifiSsid) {
      wifiSelectedNetworkIndex = i;
      break;
    }
  }
  wifiStatusMessage = (wifiNetworkCount > 0) ? "Toca una red" : "Sin redes";
}

void renderWiFiSelectionScreen() {
  gfx->fillScreen(uiColorBackground());
  gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, uiColorHeader());
  drawBatteryIndicator();
  useDefaultTextStyle();
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565_CYAN);
  gfx->setCursor(12, 34);
  gfx->print("WiFi / ");
  gfx->print(DEVICE_ID);

  gfx->setTextSize(3);
  gfx->setTextColor(RGB565_WHITE);
  gfx->setCursor(14, 64);
  gfx->print("Selecciona WiFi");

  for (int i = 0; i < wifiNetworkCount; i++) {
    const int y = WIFI_LIST_TOP + (i * WIFI_LIST_ROW_HEIGHT);
    const bool selected = (i == wifiSelectedNetworkIndex);
    const uint16_t fill = selected ? uiColorReplyBubble() : uiColorPanel();
    gfx->fillRect(12, y, gfx->width() - 24, WIFI_LIST_ROW_HEIGHT - 4, fill);
    gfx->drawRect(12, y, gfx->width() - 24, WIFI_LIST_ROW_HEIGHT - 4, RGB565_WHITE);
    useDefaultTextStyle();
    gfx->setTextSize(2);
    gfx->setTextColor(RGB565_WHITE, fill);
    gfx->setCursor(22, y + 22);
    gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiNetworkSsids[i], 20)));
    gfx->setCursor(gfx->width() - 82, y + 22);
    gfx->print(String(wifiNetworkRssi[i]));
    gfx->print(" dBm");
  }

  const int barY = gfx->height() - WIFI_ACTION_BAR_HEIGHT;
  gfx->fillRect(0, barY, gfx->width(), WIFI_ACTION_BAR_HEIGHT, uiColorHeader());
  gfx->drawFastHLine(0, barY, gfx->width(), uiColorPanel());

  const int buttonWidth = (gfx->width() - 30) / 2;
  gfx->fillRect(10, barY + 8, buttonWidth, 36, uiColorPanel());
  gfx->drawRect(10, barY + 8, buttonWidth, 36, RGB565_CYAN);
  gfx->fillRect(20 + buttonWidth, barY + 8, buttonWidth, 36, uiColorPanel());
  gfx->drawRect(20 + buttonWidth, barY + 8, buttonWidth, 36, RGB565_GREEN);

  useDefaultTextStyle();
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565_CYAN);
  gfx->setCursor(26, barY + 31);
  gfx->print("Reescanear");
  gfx->setTextColor(RGB565_GREEN);
  gfx->setCursor(30 + buttonWidth, barY + 31);
  if (configuredWifiSsid.length() > 0) {
    gfx->print("Usar guardada");
  } else {
    gfx->print("Sin guardada");
  }

  gfx->setTextColor(RGB565_YELLOW);
  gfx->setCursor(14, barY - 10);
  gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiStatusMessage, 28)));
}

String wifiKeyboardRowText(int rowIndex) {
  if (wifiKeyboardSymbols) {
    switch (rowIndex) {
      case 0: return "1234567890";
      case 1: return "!@#$%^&*()";
      case 2: return "-_=+[]{}\\";
      default: return "/?.,:;<>|";
    }
  }

  switch (rowIndex) {
    case 0: return "1234567890";
    case 1: return wifiKeyboardUppercase ? "QWERTYUIOP" : "qwertyuiop";
    case 2: return wifiKeyboardUppercase ? "ASDFGHJKL" : "asdfghjkl";
    default: return wifiKeyboardUppercase ? "ZXCVBNM.-_" : "zxcvbnm.-_";
  }
}

void renderWiFiPasswordScreen() {
  gfx->fillScreen(uiColorBackground());
  gfx->fillRect(0, 0, gfx->width(), CHAT_AREA_TOP, uiColorHeader());
  drawBatteryIndicator();
  useDefaultTextStyle();
  gfx->setTextSize(2);
  gfx->setTextColor(RGB565_CYAN);
  gfx->setCursor(12, 34);
  gfx->print("WiFi / ");
  gfx->print(DEVICE_ID);

  gfx->setTextSize(3);
  gfx->setTextColor(RGB565_WHITE);
  gfx->setCursor(14, 64);
  gfx->print("Clave WiFi");

  gfx->setTextSize(2);
  gfx->setCursor(14, 96);
  gfx->print("SSID: ");
  if (wifiSelectedNetworkIndex >= 0 && wifiSelectedNetworkIndex < wifiNetworkCount) {
    gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiNetworkSsids[wifiSelectedNetworkIndex], 24)));
  } else {
    gfx->print(asciiTextForNativeFont(trimmedServerMessage(configuredWifiSsid, 24)));
  }

  gfx->fillRect(12, 112, gfx->width() - 24, 44, uiColorPanel());
  gfx->drawRect(12, 112, gfx->width() - 24, 44, RGB565_WHITE);
  gfx->setCursor(20, 140);
  gfx->print(maskedPassword(wifiPasswordInput));

  gfx->setTextColor(RGB565_YELLOW);
  gfx->setCursor(14, 170);
  gfx->print(asciiTextForNativeFont(trimmedServerMessage(wifiStatusMessage, 28)));

  const int keyboardWidth = gfx->width() - 24;
  for (int row = 0; row < 4; row++) {
    const String rowText = wifiKeyboardRowText(row);
    const int count = rowText.length();
    const int keyWidth = (keyboardWidth - ((count - 1) * WIFI_KEY_GAP)) / count;
    const int y = WIFI_KEYBOARD_TOP + (row * (WIFI_KEY_HEIGHT + WIFI_KEY_GAP));
    for (int col = 0; col < count; col++) {
      const int x = 12 + (col * (keyWidth + WIFI_KEY_GAP));
      gfx->fillRect(x, y, keyWidth, WIFI_KEY_HEIGHT, uiColorPanel());
      gfx->drawRect(x, y, keyWidth, WIFI_KEY_HEIGHT, RGB565_WHITE);
      useDefaultTextStyle();
      gfx->setTextSize(2);
      gfx->setTextColor(RGB565_WHITE, uiColorPanel());
      gfx->setCursor(x + (keyWidth / 2) - 6, y + 28);
      gfx->print(rowText[col]);
    }
  }

  const int actionY = WIFI_KEYBOARD_TOP + (4 * (WIFI_KEY_HEIGHT + WIFI_KEY_GAP)) + 4;
  const int actionCount = 6;
  const char *labels[actionCount] = {"Redes", "Shift", wifiKeyboardSymbols ? "ABC" : "Sym", "Esp", "<-", "OK"};
  const uint16_t colors[actionCount] = {RGB565_CYAN, RGB565_YELLOW, RGB565_WHITE, RGB565_WHITE, RGB565_RED, RGB565_GREEN};
  const int actionWidth = (gfx->width() - 24 - ((actionCount - 1) * WIFI_KEY_GAP)) / actionCount;
  for (int i = 0; i < actionCount; i++) {
    const int x = 12 + (i * (actionWidth + WIFI_KEY_GAP));
    gfx->fillRect(x, actionY, actionWidth, 42, uiColorPanel());
    gfx->drawRect(x, actionY, actionWidth, 42, colors[i]);
    useDefaultTextStyle();
    gfx->setTextSize(2);
    gfx->setTextColor(colors[i], uiColorPanel());
    gfx->setCursor(x + 8, actionY + 26);
    gfx->print(labels[i]);
  }
}

void renderCurrentUi() {
  if (uiMode == UI_MODE_WIFI_LIST) {
    renderWiFiSelectionScreen();
  } else if (uiMode == UI_MODE_WIFI_PASSWORD) {
    renderWiFiPasswordScreen();
  } else {
    renderChatScreen();
  }
}

void startWiFiSelection() {
  uiMode = UI_MODE_WIFI_LIST;
  wifiSelectedNetworkIndex = -1;
  wifiPasswordInput = configuredWifiPass;
  wifiKeyboardUppercase = false;
  wifiKeyboardSymbols = false;
  wifiStatusMessage = "Configuracion WiFi";
  wifiUiTouchDown = false;
  scanWiFiNetworks();
  renderCurrentUi();
}

bool connectSelectedWifi() {
  String ssid = configuredWifiSsid;
  if (wifiSelectedNetworkIndex >= 0 && wifiSelectedNetworkIndex < wifiNetworkCount) {
    ssid = wifiNetworkSsids[wifiSelectedNetworkIndex];
  }

  ssid.trim();
  if (ssid.length() == 0) {
    wifiStatusMessage = "Selecciona una red";
    renderCurrentUi();
    return false;
  }

  saveWiFiCredentials(ssid, wifiPasswordInput);
  wifiBackgroundStarted = false;
  wifiStatusMessage = "Conectando...";
  renderCurrentUi();

  const bool connected = connectWiFi(false);
  if (connected) {
    wifiStatusMessage = "WiFi OK";
    uiMode = UI_MODE_CHAT;
    showIdlePrompt();
    return true;
  }

  wifiStatusMessage = "Clave o WiFi incorrecta";
  uiMode = UI_MODE_WIFI_PASSWORD;
  renderCurrentUi();
  return false;
}

void maybeAutoConnectConfiguredWifi() {
  if (uiMode != UI_MODE_CHAT || appState != STATE_IDLE) {
    return;
  }
  if (WiFi.status() == WL_CONNECTED || wifiConnectAttemptInProgress) {
    return;
  }
  if (configuredWifiSsid.length() == 0) {
    startWiFiSelection();
    return;
  }
  if ((millis() - lastWifiConnectAttemptMs) < WIFI_CONNECT_RETRY_MS) {
    return;
  }

  lastWifiConnectAttemptMs = millis();
  wifiConnectAttemptInProgress = true;
  startWiFiBackground();
  wifiConnectAttemptInProgress = false;
}

bool handleWifiUiTouch() {
  const uint32_t now = millis();
  if ((now - lastTouchPollMs) < TOUCH_POLL_MS) {
    return true;
  }
  lastTouchPollMs = now;

  TouchPoint touchPoint;
  if (!readTouchPoint(touchPoint)) {
    return true;
  }

  if (!touchPoint.touched) {
    if (wifiUiTouchDown) {
      const int dx = (int)wifiUiLastX - (int)wifiUiTouchStartX;
      const int dy = (int)wifiUiLastY - (int)wifiUiTouchStartY;
      const bool isTap = abs(dx) <= TOUCH_HOLD_MOVE_TOLERANCE_PX && abs(dy) <= TOUCH_HOLD_MOVE_TOLERANCE_PX;
      wifiUiTouchDown = false;
      if (!isTap) {
        return true;
      }

      const int x = wifiUiLastX;
      const int y = wifiUiLastY;
      markUserInteraction();

      if (uiMode == UI_MODE_WIFI_LIST) {
        const int barY = gfx->height() - WIFI_ACTION_BAR_HEIGHT;
        const int buttonWidth = (gfx->width() - 30) / 2;

        if (y >= WIFI_LIST_TOP && y < barY - 4) {
          const int index = (y - WIFI_LIST_TOP) / WIFI_LIST_ROW_HEIGHT;
          if (index >= 0 && index < wifiNetworkCount) {
            wifiSelectedNetworkIndex = index;
            wifiPasswordInput = (wifiNetworkSsids[index] == configuredWifiSsid) ? configuredWifiPass : "";
            wifiStatusMessage = "Introduce la clave";
            uiMode = UI_MODE_WIFI_PASSWORD;
            renderCurrentUi();
            return true;
          }
        }

        if (y >= barY + 8 && y <= barY + 44) {
          if (x >= 10 && x <= (10 + buttonWidth)) {
            scanWiFiNetworks();
            renderCurrentUi();
            return true;
          }
          if (x >= (20 + buttonWidth) && x <= (20 + (buttonWidth * 2))) {
            if (configuredWifiSsid.length() > 0) {
              wifiSelectedNetworkIndex = -1;
              wifiPasswordInput = configuredWifiPass;
              uiMode = UI_MODE_WIFI_PASSWORD;
              wifiStatusMessage = "Usando red guardada";
              renderCurrentUi();
            }
            return true;
          }
        }
      } else if (uiMode == UI_MODE_WIFI_PASSWORD) {
        const int actionY = WIFI_KEYBOARD_TOP + (4 * (WIFI_KEY_HEIGHT + WIFI_KEY_GAP)) + 4;
        if (y >= actionY && y <= actionY + 42) {
          const int actionCount = 6;
          const int actionWidth = (gfx->width() - 24 - ((actionCount - 1) * WIFI_KEY_GAP)) / actionCount;
          const int index = (x - 12) / (actionWidth + WIFI_KEY_GAP);
          if (index >= 0 && index < actionCount) {
            switch (index) {
              case 0:
                uiMode = UI_MODE_WIFI_LIST;
                wifiStatusMessage = "Selecciona una red";
                renderCurrentUi();
                return true;
              case 1:
                wifiKeyboardUppercase = !wifiKeyboardUppercase;
                renderCurrentUi();
                return true;
              case 2:
                wifiKeyboardSymbols = !wifiKeyboardSymbols;
                renderCurrentUi();
                return true;
              case 3:
                wifiPasswordInput += " ";
                renderCurrentUi();
                return true;
              case 4:
                if (wifiPasswordInput.length() > 0) {
                  wifiPasswordInput.remove(wifiPasswordInput.length() - 1);
                }
                renderCurrentUi();
                return true;
              case 5:
                connectSelectedWifi();
                return true;
            }
          }
        }

        if (y >= WIFI_KEYBOARD_TOP && y < actionY - 4) {
          const int row = (y - WIFI_KEYBOARD_TOP) / (WIFI_KEY_HEIGHT + WIFI_KEY_GAP);
          if (row >= 0 && row < 4) {
            const String rowText = wifiKeyboardRowText(row);
            const int count = rowText.length();
            const int keyWidth = ((gfx->width() - 24) - ((count - 1) * WIFI_KEY_GAP)) / count;
            for (int col = 0; col < count; col++) {
              const int keyX = 12 + (col * (keyWidth + WIFI_KEY_GAP));
              if (x >= keyX && x <= (keyX + keyWidth)) {
                wifiPasswordInput += rowText[col];
                renderCurrentUi();
                return true;
              }
            }
          }
        }
      }
    }
    return true;
  }

  if (!wifiUiTouchDown) {
    wifiUiTouchDown = true;
    wifiUiTouchStartX = touchPoint.x;
    wifiUiTouchStartY = touchPoint.y;
  }
  wifiUiLastX = touchPoint.x;
  wifiUiLastY = touchPoint.y;
  return true;
}


