# Language Support

**English (`en-US`)** is the official language of Project Ouroboros and the default on every fresh installation, regardless of your Windows display language or region.

## Supported Application UI Languages

Both the WPF launcher and the native in-game `F1` settings menu share UTF-8 JSON catalogs under `localization/`:

| Code | Language |
| :--- | :--- |
| `en-US` | English *(Default)* |
| `zh-CN` | Simplified Chinese (简体中文) |
| `ja-JP` | Japanese (日本語) |
| `pt-BR` | Brazilian Portuguese (Português do Brasil) |
| `es-ES` | Spanish (Español) |

## Changing Interface Language

1. Open the **Language** tab in the launcher and select your preferred language card.
2. The launcher updates immediately and writes `[ouroboros] ui_language = <code>` to `nxrt.ini`.
3. On the next game launch, the native `F1` menu loads the same language automatically. Any missing translation keys fall back cleanly to English.

## Game Text & Voice Languages

- **Game text language** is configured independently via `[system] language` in `nxrt.ini` (defaults to `BritishEnglish`, which maps to XC3's English text assets).
- **Spoken voice language** is selected directly inside Xenoblade Chronicles 3's own in-game options menu.
- Changing the launcher / `F1` interface language never overwrites your in-game text or voice selection.

## CJK Font Rendering

- The WPF launcher relies on standard Windows font fallback for Japanese and Simplified Chinese glyphs.
- The native ImGui `F1` overlay uses system fonts where available and supports loading a locally staged **Source Han Sans** (`SIL OFL-1.1`) font when present.
