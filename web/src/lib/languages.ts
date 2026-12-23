/** The languages the mic can be told to expect (kohda/src/kohda/cloud/voice.py LANGUAGES has the same codes).
 *  "auto": Gemini tells by itself. Naming one helps where languages sound alike (Urdu and Hindi). */
export type MicLanguage = { code: string; name: string; native?: string; short: string };

const list: [code: string, name: string, native?: string][] = [
  ["en", "English"],
  ["ur", "Urdu", "اردو"],
  ["hi", "Hindi", "हिन्दी"],
  ["ar", "Arabic", "العربية"],
  ["es", "Spanish", "Español"],
  ["zh", "Chinese", "中文"],
  ["fr", "French", "Français"],
  ["de", "German", "Deutsch"],
  ["pt", "Portuguese", "Português"],
  ["it", "Italian", "Italiano"],
  ["pl", "Polish", "Polski"],
  ["ru", "Russian", "Русский"],
  ["uk", "Ukrainian", "Українська"],
  ["tr", "Turkish", "Türkçe"],
  ["fa", "Persian", "فارسی"],
  ["ps", "Pashto", "پښتو"],
  ["pa", "Punjabi", "ਪੰਜਾਬੀ"],
  ["bn", "Bengali", "বাংলা"],
  ["gu", "Gujarati", "ગુજરાતી"],
  ["mr", "Marathi", "मराठी"],
  ["ta", "Tamil", "தமிழ்"],
  ["te", "Telugu", "తెలుగు"],
  ["ko", "Korean", "한국어"],
  ["ja", "Japanese", "日本語"],
  ["vi", "Vietnamese", "Tiếng Việt"],
  ["tl", "Tagalog"],
  ["id", "Indonesian", "Bahasa Indonesia"],
  ["ms", "Malay", "Bahasa Melayu"],
  ["th", "Thai", "ไทย"],
  ["nl", "Dutch", "Nederlands"],
  ["sv", "Swedish", "Svenska"],
  ["el", "Greek", "Ελληνικά"],
  ["he", "Hebrew", "עברית"],
  ["sw", "Swahili", "Kiswahili"],
];

export const AUTO: MicLanguage = { code: "auto", name: "Any language", short: "Auto" };

export const MIC_LANGUAGES: MicLanguage[] = [
  AUTO,
  ...list.map(([code, name, native]) => ({ code, name, native, short: code.toUpperCase() })),
];

export const micLanguage = (code: string): MicLanguage => MIC_LANGUAGES.find((l) => l.code === code) ?? AUTO;

/** For the browser's own speech recognition (the fallback): its language tag, or the page's. */
export const browserLang = (code: string): string | undefined => (code === "auto" ? undefined : code);
