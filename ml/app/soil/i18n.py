"""Farmer-facing text in English, Tamil and Hindi.

Tamil and Hindi strings were written for this MVP and need review by a native
speaker with farm-extension experience before a field pilot.
"""
from __future__ import annotations

LANGS = ("en", "ta", "hi")

_T: dict[str, dict[str, str]] = {
    # --- field labels -------------------------------------------------------
    "label_nitrogen": {"en": "Nitrogen (N)", "ta": "தழைச்சத்து (N)", "hi": "नाइट्रोजन (N)"},
    "label_phosphorus": {"en": "Phosphorus (P)", "ta": "மணிச்சத்து (P)", "hi": "फॉस्फोरस (P)"},
    "label_potassium": {"en": "Potassium (K)", "ta": "சாம்பல்சத்து (K)", "hi": "पोटाश (K)"},
    # Same words, the formula the card prints: the number asked for is P2O5 or K2O, not the element.
    "label_phosphorus_oxide": {"en": "Phosphorus (P₂O₅)", "ta": "மணிச்சத்து (P₂O₅)", "hi": "फॉस्फोरस (P₂O₅)"},
    "label_potassium_oxide": {"en": "Potassium (K₂O)", "ta": "சாம்பல்சத்து (K₂O)", "hi": "पोटाश (K₂O)"},
    # The card does not settle which of the two it prints; the answer box makes the farmer choose.
    "label_phosphorus_open": {"en": "Phosphorus (P / P₂O₅)", "ta": "மணிச்சத்து (P / P₂O₅)", "hi": "फॉस्फोरस (P / P₂O₅)"},
    "label_potassium_open": {"en": "Potassium (K / K₂O)", "ta": "சாம்பல்சத்து (K / K₂O)", "hi": "पोटाश (K / K₂O)"},
    "label_report": {"en": "Report", "ta": "அறிக்கை", "hi": "रिपोर्ट"},
    "label_target": {"en": "Yield target", "ta": "மகசூல் இலக்கு", "hi": "उपज लक्ष्य"},
    "label_profile": {"en": "Soil type and season", "ta": "மண் வகை மற்றும் பருவம்", "hi": "मिट्टी का प्रकार और मौसम"},

    # --- questions (the refusal moments) -------------------------------------
    "q_missing": {
        "en": "{label} is not on the report. Please type the value.",
        "ta": "{label} அளவு அறிக்கையில் இல்லை. தயவுசெய்து அதை உள்ளிடவும்.",
        "hi": "{label} का मान रिपोर्ट में नहीं है। कृपया इसे दर्ज करें।",
    },
    "q_needed": {
        "en": "{label} is needed for the calculation. Please type the value from your report.",
        "ta": "கணக்கீட்டுக்கு {label} அளவு தேவை. உங்கள் அறிக்கையிலிருந்து அதை உள்ளிடவும்.",
        "hi": "गणना के लिए {label} का मान ज़रूरी है। कृपया अपनी रिपोर्ट से इसे दर्ज करें।",
    },
    "q_unreadable": {
        "en": "{label} can't be read clearly. Please type the value or retake the photo.",
        "ta": "{label} அளவு தெளிவாக இல்லை. அதை உள்ளிடவும் அல்லது மீண்டும் புகைப்படம் எடுக்கவும்.",
        "hi": "{label} का मान साफ़ पढ़ा नहीं जा रहा। कृपया इसे दर्ज करें या फिर से फ़ोटो लें।",
    },
    "q_no_unit": {
        "en": "{label} has no unit printed. Is it kg/ha, ppm or kg/acre?",
        "ta": "{label} அளவுக்கு அலகு குறிப்பிடப்படவில்லை. அது கிலோ/ஹெக்டேரா, ppm-ஆ அல்லது கிலோ/ஏக்கரா?",
        "hi": "{label} के साथ इकाई नहीं छपी है। यह किलो/हेक्टेयर, ppm या किलो/एकड़ है?",
    },
    "q_unknown_unit": {
        "en": "{label} is printed in “{unit}”, which isn't recognised. Please type the value in kg/ha.",
        "ta": "{label} அலகு “{unit}” புரியவில்லை. அளவை கிலோ/ஹெக்டேரில் உள்ளிடவும்.",
        "hi": "{label} की इकाई “{unit}” पहचानी नहीं गई। कृपया मान किलो/हेक्टेयर में दर्ज करें।",
    },
    "q_implausible": {
        "en": "{label} = {value} {unit} looks unusual. Please check the report and confirm the value.",
        "ta": "{label} = {value} {unit} வழக்கத்துக்கு மாறாக உள்ளது. அறிக்கையைச் சரிபார்த்து அளவை உறுதிப்படுத்தவும்.",
        "hi": "{label} = {value} {unit} असामान्य लगता है। कृपया रिपोर्ट देखकर मान की पुष्टि करें।",
    },
    # Tamil and Hindi say "{label} is not on the report", the sentence of q_missing: a new sentence about doses needs a
    # native reader first.
    "q_not_tested": {
        "en": "{label} is 0 on the report. A 0 usually means the laboratory did not test it, not that the soil has none, "
              "so it can't be used for a dose. Ask the laboratory for the value, and type it here.",
        "ta": "{label} அளவு அறிக்கையில் இல்லை. தயவுசெய்து அதை உள்ளிடவும்.",
        "hi": "{label} का मान रिपोर्ट में नहीं है। कृपया इसे दर्ज करें।",
    },
    # Tamil and Hindi use the sentence of q_unreadable, for the same reason; the label names both formulas.
    "q_no_basis": {
        "en": "{label}: it can't be read which of the two the report prints. The same number means a different dose. "
              "Please choose the printed one and check the number.",
        "ta": "{label} அளவு தெளிவாக இல்லை. அதை உள்ளிடவும் அல்லது மீண்டும் புகைப்படம் எடுக்கவும்.",
        "hi": "{label} का मान साफ़ पढ़ा नहीं जा रहा। कृपया इसे दर्ज करें या फिर से फ़ोटो लें।",
    },
    "q_not_a_report": {
        "en": "This doesn't look like a soil test report. Please upload a Soil Health Card or lab report.",
        "ta": "இது மண் பரிசோதனை அறிக்கையாகத் தெரியவில்லை. மண் வள அட்டை அல்லது ஆய்வக அறிக்கையைப் பதிவேற்றவும்.",
        "hi": "यह मृदा परीक्षण रिपोर्ट नहीं लगती। कृपया मृदा स्वास्थ्य कार्ड या लैब रिपोर्ट अपलोड करें।",
    },
    "q_target_too_high": {
        "en": "These equations were tested for a yield target of {max} q/ha on this soil. Choose {max} or lower.",
        "ta": "இந்த மண்ணுக்கு சமன்பாடுகள் {max} குவிண்டால்/ஹெக்டேர் இலக்குக்கே சோதிக்கப்பட்டன. {max} அல்லது அதற்குக் குறைவாகத் தேர்ந்தெடுக்கவும்.",
        "hi": "इस मिट्टी पर ये समीकरण {max} क्विंटल/हेक्टेयर लक्ष्य के लिए परखे गए थे। {max} या उससे कम चुनें।",
    },
    "q_bad_target": {
        "en": "Enter a yield target greater than zero.",
        "ta": "பூஜ்ஜியத்தை விட அதிகமான மகசூல் இலக்கை உள்ளிடவும்.",
        "hi": "शून्य से अधिक उपज लक्ष्य दर्ज करें।",
    },
    "q_unknown_profile": {
        "en": "Choose your soil type and season from the list.",
        "ta": "பட்டியலிலிருந்து உங்கள் மண் வகை மற்றும் பருவத்தைத் தேர்ந்தெடுக்கவும்.",
        "hi": "सूची से अपनी मिट्टी का प्रकार और मौसम चुनें।",
    },

    # --- warnings on a finished plan ------------------------------------------
    "w_outside_range": {
        "en": "{label} {value} kg/ha is outside the range these equations were tested on ({lo}–{hi} kg/ha). Treat the dose as approximate and check with your agriculture officer.",
        "ta": "{label} {value} கிலோ/ஹெக்டேர், இந்த சமன்பாடுகள் சோதிக்கப்பட்ட வரம்புக்கு ({lo}–{hi} கிலோ/ஹெக்டேர்) வெளியே உள்ளது. அளவைத் தோராயமாகக் கருதி, உங்கள் வேளாண் அலுவலரிடம் உறுதிப்படுத்தவும்.",
        "hi": "{label} {value} किलो/हेक्टेयर उस सीमा ({lo}–{hi} किलो/हेक्टेयर) से बाहर है जिस पर ये समीकरण परखे गए थे। मात्रा को अनुमानित मानें और अपने कृषि अधिकारी से पुष्टि करें।",
    },
    "w_low_dose": {
        "en": "The {nutrient} dose is below half the blanket recommendation ({blanket} kg/ha). Confirm with your agriculture officer before cutting it this far.",
        "ta": "{nutrient} அளவு பொதுப் பரிந்துரையின் ({blanket} கிலோ/ஹெக்டேர்) பாதிக்கும் குறைவு. இவ்வளவு குறைப்பதற்கு முன் உங்கள் வேளாண் அலுவலரிடம் உறுதிப்படுத்தவும்.",
        "hi": "{nutrient} की मात्रा सामान्य सिफ़ारिश ({blanket} किलो/हेक्टेयर) के आधे से कम है। इतना घटाने से पहले अपने कृषि अधिकारी से पुष्टि करें।",
    },
    "w_p_floor": {
        "en": "Phosphorus is set to the minimum of {floor} kg P₂O₅/ha used in the TNAU tables.",
        "ta": "மணிச்சத்து, TNAU அட்டவணைகளில் உள்ள குறைந்தபட்ச அளவான {floor} கிலோ P₂O₅/ஹெக்டேராக அமைக்கப்பட்டுள்ளது.",
        "hi": "फॉस्फोरस को TNAU तालिकाओं में प्रयुक्त न्यूनतम {floor} किलो P₂O₅/हेक्टेयर पर रखा गया है।",
    },
    "w_dap_covers_n": {
        "en": "DAP already supplies all the nitrogen needed, so no urea is required.",
        "ta": "தேவையான தழைச்சத்து முழுவதையும் டிஏபியே தருகிறது; யூரியா தேவையில்லை.",
        "hi": "डीएपी से ही पूरी नाइट्रोजन मिल जाती है, इसलिए यूरिया की ज़रूरत नहीं।",
    },

    # --- plan text -------------------------------------------------------------
    "summary": {
        "en": "Fertilizer for {area} {area_unit} of {crop} ({season}), yield target {target} q/ha:",
        "ta": "{area} {area_unit} {crop} ({season}) பயிருக்கான உரம், மகசூல் இலக்கு {target} குவிண்டால்/ஹெக்டேர்:",
        "hi": "{area} {area_unit} {crop} ({season}) के लिए खाद, उपज लक्ष्य {target} क्विंटल/हेक्टेयर:",
    },
    "line": {
        "en": "{name}: {kg} kg (about {bags} bags of {bag_kg} kg)",
        "ta": "{name}: {kg} கிலோ (சுமார் {bags} மூட்டை, மூட்டைக்கு {bag_kg} கிலோ)",
        "hi": "{name}: {kg} किलो (लगभग {bags} बोरी, {bag_kg} किलो प्रति बोरी)",
    },
    "line_one": {  # exactly one bag: English needs the singular
        "en": "{name}: {kg} kg (about 1 bag of {bag_kg} kg)",
        "ta": "{name}: {kg} கிலோ (சுமார் 1 மூட்டை, மூட்டைக்கு {bag_kg} கிலோ)",
        "hi": "{name}: {kg} किलो (लगभग 1 बोरी, {bag_kg} किलो प्रति बोरी)",
    },
    "disclaimer": {
        "en": "Calculated from TNAU soil-test crop-response equations. Not a substitute for your agriculture officer's advice. Follow TNAU's split schedule for applying N and K.",
        "ta": "TNAU மண் பரிசோதனை-பயிர் பிரதிபலிப்பு சமன்பாடுகளின் அடிப்படையில் கணக்கிடப்பட்டது. உங்கள் வேளாண் அலுவலரின் ஆலோசனைக்கு மாற்றாகாது. தழை மற்றும் சாம்பல் சத்தை TNAU பரிந்துரைக்கும் பிரிவுகளாக இடவும்.",
        "hi": "TNAU के मृदा परीक्षण-फ़सल प्रतिक्रिया समीकरणों से गणना की गई। यह आपके कृषि अधिकारी की सलाह का विकल्प नहीं है। N और K को TNAU की बँटवारा अनुसूची के अनुसार डालें।",
    },

    # --- vocabulary -------------------------------------------------------------
    "product_urea": {"en": "Urea", "ta": "யூரியா", "hi": "यूरिया"},
    "product_dap": {"en": "DAP", "ta": "டிஏபி", "hi": "डीएपी"},
    "product_mop": {"en": "Potash (MOP)", "ta": "பொட்டாஷ் (MOP)", "hi": "पोटाश (एमओपी)"},
    "crop_rice": {"en": "rice", "ta": "நெல்", "hi": "धान"},
    "season_kharif": {"en": "kharif", "ta": "காரீஃப்", "hi": "खरीफ"},
    "season_rabi": {"en": "rabi", "ta": "ராபி", "hi": "रबी"},
    "unit_acre": {"en": "acre", "ta": "ஏக்கர்", "hi": "एकड़"},
    "unit_ha": {"en": "ha", "ta": "ஹெக்டேர்", "hi": "हेक्टेयर"},
    "unit_cent": {"en": "cents", "ta": "சென்ட்", "hi": "सेंट"},
    "rating_low": {"en": "Low", "ta": "குறைவு", "hi": "कम"},
    "rating_medium": {"en": "Medium", "ta": "நடுத்தரம்", "hi": "मध्यम"},
    "rating_high": {"en": "High", "ta": "அதிகம்", "hi": "अधिक"},
}


def t(lang: str, key: str, **params) -> str:
    entry = _T[key]
    text = entry.get(lang) or entry["en"]
    return text.format(**params) if params else text
