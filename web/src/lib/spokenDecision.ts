// From the Hub (frontend/src/lib/spokenDecision.ts).
// "Yes, do it" / "haan kar do" / "ہاں کر دو" while a Confirm card is showing means the card's button, not a new question
// (a new question drops the change). Only whole messages that say nothing else count; anything longer goes to Kohda.
const YES = `yes|yes please|yeah|yep|yup|sure|ok|okay|confirm|confirmed|confirm it|yes confirm|yes confirm it|do it|yes do it|ok do it|okay do it
go ahead|yes go ahead|proceed|yes proceed
haan|han|haan ji|han ji|ji|ji haan|ji han|theek hai|thik hai|haan theek hai|kar do|kardo|kar dein|haan kar do|haan kardo|han kar do|han kardo|ji kar do|ji kardo|confirm kar do|confirm kardo|haan confirm kar do|haan confirm kardo
ہاں|ہاں جی|جی|جی ہاں|ٹھیک ہے|ہاں ٹھیک ہے|کر دو|کردو|کر دیں|ہاں کر دو|ہاں کردو|ہاں کر دیں|جی کر دو|جی کر دیں|کنفرم|کنفرم کر دو|کنفرم کردو|کنفرم کر دیں|ہاں کنفرم کر دو
हाँ|हां|हाँ जी|हां जी|जी|जी हाँ|जी हां|ठीक है|हाँ ठीक है|हां ठीक है|कर दो|कर दीजिए|हाँ कर दो|हां कर दो|जी कर दो|कन्फर्म|कन्फर्म कर दो|कंफर्म|कंफर्म कर दो`;
const NO = `no|nope|no thanks|cancel|cancel it|no cancel|no cancel it|don't|don't do it|no don't|stop
nahi|nahin|nahi ji|ji nahi|mat karo|nahi mat karo|rehne do|cancel kar do|cancel kardo
نہیں|نہیں جی|جی نہیں|مت کرو|نہیں مت کرو|رہنے دو|کینسل|کینسل کر دو|کینسل کردو
नहीं|नही|जी नहीं|मत करो|नहीं मत करो|रहने दो|कैंसल|कैंसल कर दो|कैंसिल|कैंसिल कर दो`;

const normal = (text: string) =>
  text
    .normalize("NFC")
    .toLowerCase()
    .replace(/[’‘]/g, "'")
    .replace(/[.,!?;:"…،۔؟।]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
const set = (list: string) => new Set(list.split(/[|\n]/).map(normal));
const yes = set(YES);
const no = set(NO);

export function spokenDecision(text: string): "confirm" | "cancel" | null {
  const said = normal(text);
  return yes.has(said) ? "confirm" : no.has(said) ? "cancel" : null;
}
