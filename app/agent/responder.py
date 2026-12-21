"""Reply templates in en / hinglish / hi / ta. Deterministic and promise-free by construction
(tests run every template through guards.check_outgoing). Only our own code fills in values.
"""

from datetime import date

T: dict[str, dict[str, str]] = {
    "greet_reschedule": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). Our courier could not reach you today. Do you still want it? Tell us a day (today to 3 days ahead, no Sundays) and a time: morning, afternoon or evening. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se baat kar rahe hain, aapke {brand} order ({item}) ke baare mein. Courier aapse mil nahi paya. Kya aapko order chahiye? Din batayein (aaj se 3 din tak, Sunday nahi) aur time: subah, dopahar ya shaam. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, हम Dellivery से आपके {brand} ऑर्डर ({item}) के बारे में बात कर रहे हैं। कूरियर आपसे संपर्क नहीं कर पाया। क्या आपको ऑर्डर चाहिए? दिन बताइए (आज से 3 दिन तक, रविवार नहीं) और समय: सुबह, दोपहर या शाम। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery இலிருந்து பேசுகிறோம். கூரியர் உங்களை தொடர்புகொள்ள முடியவில்லை. ஆர்டர் இன்னும் வேண்டுமா? ஒரு நாள் (இன்று முதல் 3 நாட்களுக்குள், ஞாயிறு இல்லை) மற்றும் நேரம் சொல்லுங்கள்: காலை, மதியம் அல்லது மாலை. செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "greet_address": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). Our courier could not deliver because {problem}. Please send your full address with house/flat number, a nearby landmark and the 6-digit pincode. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se baat kar rahe hain, aapke {brand} order ({item}) ke baare mein. Courier deliver nahi kar paya kyunki {problem}. Please poora address bhejiye: house/flat number, paas ka landmark aur 6 digit pincode. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, हम Dellivery से आपके {brand} ऑर्डर ({item}) के बारे में बात कर रहे हैं। कूरियर डिलीवरी नहीं कर पाया क्योंकि {problem}। कृपया पूरा पता भेजें: मकान/फ्लैट नंबर, पास का कोई लैंडमार्क और 6 अंकों का पिनकोड। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery இலிருந்து பேசுகிறோம். {problem} என்பதால் கூரியர் டெலிவரி செய்ய முடியவில்லை. வீடு/பிளாட் எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடுடன் முழு முகவரியை அனுப்புங்கள். செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "greet_handoff": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). A member of our team will message you here shortly. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}) ke baare mein. Hamari team ka koi member jaldi aapko yahan message karega. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}) के बारे में। हमारी टीम का कोई सदस्य जल्द ही यहाँ संदेश करेगा। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery இலிருந்து. எங்கள் குழுவினர் விரைவில் இங்கே தொடர்புகொள்வார்கள். செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "ask_date_slot": {
        "en": "Which day (today to 3 days ahead, no Sundays) and which time suits you: morning, afternoon or evening?",
        "hinglish": "Kaunsa din (aaj se 3 din tak, Sunday nahi) aur kaunsa time theek rahega: subah, dopahar ya shaam?",
        "hi": "कौन सा दिन (आज से 3 दिन तक, रविवार नहीं) और कौन सा समय ठीक रहेगा: सुबह, दोपहर या शाम?",
        "ta": "எந்த நாள் (இன்று முதல் 3 நாட்களுக்குள், ஞாயிறு இல்லை), எந்த நேரம் வசதி: காலை, மதியம் அல்லது மாலை?",
    },
    "ask_date": {
        "en": "Got it, {slot}. Which day: today, tomorrow, or up to 3 days ahead (no Sundays)?",
        "hinglish": "Theek hai, {slot}. Kaunsa din: aaj, kal, ya 3 din tak (Sunday nahi)?",
        "hi": "ठीक है, {slot}। कौन सा दिन: आज, कल, या 3 दिन तक (रविवार नहीं)?",
        "ta": "சரி, {slot}. எந்த நாள்: இன்று, நாளை, அல்லது 3 நாட்களுக்குள் (ஞாயிறு இல்லை)?",
    },
    "ask_slot": {
        "en": "Got it, {date}. Which time: morning (9am-12pm), afternoon (12-4pm) or evening (4-8pm)?",
        "hinglish": "Theek hai, {date}. Kaunsa time: subah (9-12), dopahar (12-4) ya shaam (4-8)?",
        "hi": "ठीक है, {date}। कौन सा समय: सुबह (9-12), दोपहर (12-4) या शाम (4-8)?",
        "ta": "சரி, {date}. எந்த நேரம்: காலை (9-12), மதியம் (12-4) அல்லது மாலை (4-8)?",
    },
    "date_sunday": {
        "en": "We don't deliver on Sundays.",
        "hinglish": "Sunday ko delivery nahi hoti.",
        "hi": "रविवार को डिलीवरी नहीं होती।",
        "ta": "ஞாயிறு அன்று டெலிவரி இல்லை.",
    },
    "date_too_far": {
        "en": "We can re-deliver only up to 3 days from today. Please pick an earlier day.",
        "hinglish": "Hum sirf aaj se 3 din tak dobara deliver kar sakte hain. Please pehle ka din chuniye.",
        "hi": "हम आज से सिर्फ 3 दिन तक दोबारा डिलीवरी कर सकते हैं। कृपया पहले का कोई दिन चुनें।",
        "ta": "இன்று முதல் 3 நாட்களுக்குள் மட்டுமே மீண்டும் டெலிவரி செய்ய முடியும். முந்தைய நாளை தேர்வு செய்யுங்கள்.",
    },
    "date_past": {
        "en": "That time has already passed.",
        "hinglish": "Woh time nikal chuka hai.",
        "hi": "वह समय निकल चुका है।",
        "ta": "அந்த நேரம் ஏற்கனவே கடந்துவிட்டது.",
    },
    "confirm_reschedule": {
        "en": "So: re-delivery on {date}, {slot}. Is that correct? (yes/no)",
        "hinglish": "Toh: dobara delivery {date}, {slot}. Kya yeh sahi hai? (haan/nahi)",
        "hi": "तो: दोबारा डिलीवरी {date}, {slot}। क्या यह सही है? (हाँ/नहीं)",
        "ta": "சரி: மீண்டும் டெலிவரி {date}, {slot}. இது சரியா? (ஆம்/இல்லை)",
    },
    "confirm_address": {
        "en": "So: deliver to {line1}, near {landmark}, pincode {pincode}. Is that correct? (yes/no)",
        "hinglish": "Toh: delivery address {line1}, {landmark} ke paas, pincode {pincode}. Kya yeh sahi hai? (haan/nahi)",
        "hi": "तो: डिलीवरी का पता {line1}, {landmark} के पास, पिनकोड {pincode}। क्या यह सही है? (हाँ/नहीं)",
        "ta": "சரி: டெலிவரி முகவரி {line1}, {landmark} அருகில், பின்கோடு {pincode}. இது சரியா? (ஆம்/இல்லை)",
    },
    "confirm_rto": {
        "en": "Understood. So we will cancel this delivery and return the parcel to {brand}. Is that correct? (yes/no)",
        "hinglish": "Samajh gaye. Toh hum yeh delivery cancel karke parcel {brand} ko wapas bhej denge. Kya yeh sahi hai? (haan/nahi)",
        "hi": "समझ गए। तो हम यह डिलीवरी रद्द करके पार्सल {brand} को वापस भेज देंगे। क्या यह सही है? (हाँ/नहीं)",
        "ta": "புரிந்தது. இந்த டெலிவரியை ரத்து செய்து பார்சலை {brand} க்கு திருப்பி அனுப்புவோம். இது சரியா? (ஆம்/இல்லை)",
    },
    "ask_address_missing": {
        "en": "Thanks. Please also send: {missing}.",
        "hinglish": "Shukriya. Please yeh bhi bhejiye: {missing}.",
        "hi": "धन्यवाद। कृपया यह भी भेजें: {missing}।",
        "ta": "நன்றி. இதையும் அனுப்புங்கள்: {missing}.",
    },
    "pincode_invalid": {
        "en": "{pincode} doesn't look like a valid pincode. Please send the 6-digit pincode.",
        "hinglish": "{pincode} sahi pincode nahi lag raha. Please 6 digit ka pincode bhejiye.",
        "hi": "{pincode} सही पिनकोड नहीं लग रहा। कृपया 6 अंकों का पिनकोड भेजें।",
        "ta": "{pincode} சரியான பின்கோடு போல் இல்லை. 6 இலக்க பின்கோடை அனுப்புங்கள்.",
    },
    "pincode_unserviceable": {
        "en": "Sorry, we don't deliver to pincode {pincode} yet. Please check the pincode and send it again.",
        "hinglish": "Sorry, pincode {pincode} par abhi delivery nahi hoti. Please pincode check karke dobara bhejiye.",
        "hi": "क्षमा करें, पिनकोड {pincode} पर अभी डिलीवरी नहीं होती। कृपया पिनकोड जाँचकर दोबारा भेजें।",
        "ta": "மன்னிக்கவும், பின்கோடு {pincode} க்கு இன்னும் டெலிவரி இல்லை. பின்கோடை சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
    },
    "pincode_city_check": {
        "en": "Pincode {pincode} doesn't look like a {city} pincode. Is it correct? If not, please send the right one.",
        "hinglish": "Pincode {pincode} {city} ka nahi lag raha. Kya yeh sahi hai? Nahi toh sahi pincode bhejiye.",
        "hi": "पिनकोड {pincode} {city} का नहीं लग रहा। क्या यह सही है? नहीं तो सही पिनकोड भेजें।",
        "ta": "பின்கோடு {pincode} {city} பின்கோடு போல் இல்லை. இது சரியா? இல்லையெனில் சரியானதை அனுப்புங்கள்.",
    },
    "done_reschedule": {
        "en": "Done! Your re-delivery is booked for {date}, {slot}. Please keep the cash ready. Thank you!",
        "hinglish": "Ho gaya! Aapki dobara delivery {date}, {slot} ke liye book hai. Please cash ready rakhein. Dhanyavaad!",
        "hi": "हो गया! आपकी दोबारा डिलीवरी {date}, {slot} के लिए बुक है। कृपया नकद तैयार रखें। धन्यवाद!",
        "ta": "முடிந்தது! மீண்டும் டெலிவரி {date}, {slot} க்கு பதிவு செய்யப்பட்டது. பணத்தை தயாராக வைத்திருங்கள். நன்றி!",
    },
    "done_address": {
        "en": "Done! Your address is updated. The courier will try again on the next delivery run. Thank you!",
        "hinglish": "Ho gaya! Aapka address update ho gaya hai. Courier agle delivery run mein phir aayega. Dhanyavaad!",
        "hi": "हो गया! आपका पता अपडेट हो गया है। कूरियर अगली डिलीवरी में फिर आएगा। धन्यवाद!",
        "ta": "முடிந்தது! உங்கள் முகவரி புதுப்பிக்கப்பட்டது. அடுத்த டெலிவரி சுற்றில் கூரியர் மீண்டும் வருவார். நன்றி!",
    },
    "done_rto": {
        "en": "Done. The parcel will be returned to {brand}. Thank you for letting us know.",
        "hinglish": "Ho gaya. Parcel {brand} ko wapas bhej diya jayega. Batane ke liye shukriya.",
        "hi": "हो गया। पार्सल {brand} को वापस भेज दिया जाएगा। बताने के लिए धन्यवाद।",
        "ta": "முடிந்தது. பார்சல் {brand} க்கு திருப்பி அனுப்பப்படும். தெரிவித்ததற்கு நன்றி.",
    },
    "write_pending": {
        "en": "Thanks, I've noted this. Our team will confirm it with you here shortly.",
        "hinglish": "Shukriya, maine note kar liya hai. Hamari team jaldi yahan confirm karegi.",
        "hi": "धन्यवाद, मैंने नोट कर लिया है। हमारी टीम जल्द ही यहाँ पुष्टि करेगी।",
        "ta": "நன்றி, குறித்துக்கொண்டேன். எங்கள் குழு விரைவில் இங்கே உறுதிப்படுத்தும்.",
    },
    "what_to_change": {
        "en": "No problem. What should we change?",
        "hinglish": "Koi baat nahi. Kya badalna hai?",
        "hi": "कोई बात नहीं। क्या बदलना है?",
        "ta": "பரவாயில்லை. எதை மாற்ற வேண்டும்?",
    },
    "after_done": {
        "en": "You're all set. If you want to change anything, just tell me here.",
        "hinglish": "Sab set hai. Kuch badalna ho toh yahan bataiye.",
        "hi": "सब तय है। कुछ बदलना हो तो यहाँ बताइए।",
        "ta": "எல்லாம் தயார். ஏதாவது மாற்ற வேண்டுமெனில் இங்கே சொல்லுங்கள்.",
    },
    "stop_ack": {
        "en": "Okay, you won't get any more messages from us.",
        "hinglish": "Theek hai, aapko ab humse koi message nahi aayega.",
        "hi": "ठीक है, अब आपको हमसे कोई संदेश नहीं आएगा।",
        "ta": "சரி, இனி எங்களிடமிருந்து எந்த செய்தியும் வராது.",
    },
    "abuse_close": {
        "en": "Sorry for the trouble. I'll stop here. If you need help with this order, please contact {brand} customer support.",
        "hinglish": "Pareshani ke liye maafi. Main yahin rukta hoon. Is order mein madad ke liye {brand} customer support se baat karein.",
        "hi": "परेशानी के लिए क्षमा करें। मैं यहीं रुकता हूँ। इस ऑर्डर में मदद के लिए {brand} कस्टमर सपोर्ट से संपर्क करें।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இங்கே நிறுத்துகிறேன். இந்த ஆர்டருக்கு உதவி தேவைப்பட்டால் {brand} வாடிக்கையாளர் சேவையை தொடர்புகொள்ளுங்கள்.",
    },
    "no_promise": {
        "en": "I can't arrange that on this chat. For payment or price questions, please contact {brand} customer support.",
        "hinglish": "Yeh main is chat par nahi kar sakta. Payment ya price ke sawaal ke liye {brand} customer support se baat karein.",
        "hi": "यह मैं इस चैट पर नहीं कर सकता। भुगतान या कीमत के सवाल के लिए {brand} कस्टमर सपोर्ट से संपर्क करें।",
        "ta": "இதை இந்த சாட்டில் செய்ய முடியாது. கட்டணம் அல்லது விலை பற்றி {brand} வாடிக்கையாளர் சேவையை தொடர்புகொள்ளுங்கள்.",
    },
    "redirect": {
        "en": "I can only help with your {brand} delivery here.",
        "hinglish": "Main yahan sirf aapki {brand} delivery mein madad kar sakta hoon.",
        "hi": "मैं यहाँ सिर्फ आपकी {brand} डिलीवरी में मदद कर सकता हूँ।",
        "ta": "இங்கே உங்கள் {brand} டெலிவரிக்கு மட்டுமே உதவ முடியும்.",
    },
    "offer_human": {
        "en": "If you prefer, a member of our team can help you here; just reply 'agent'.",
        "hinglish": "Aap chahein toh hamari team ka member yahan madad karega; bas 'agent' likhiye.",
        "hi": "आप चाहें तो हमारी टीम का सदस्य यहाँ मदद करेगा; बस 'agent' लिखें।",
        "ta": "விரும்பினால், எங்கள் குழுவினர் இங்கே உதவுவார்கள்; 'agent' என அனுப்புங்கள்.",
    },
    "handoff": {
        "en": "Sure. A member of our team will reply to you here shortly.",
        "hinglish": "Zaroor. Hamari team ka member jaldi yahan reply karega.",
        "hi": "ज़रूर। हमारी टीम का सदस्य जल्द ही यहाँ जवाब देगा।",
        "ta": "நிச்சயமாக. எங்கள் குழுவினர் விரைவில் இங்கே பதில் அளிப்பார்கள்.",
    },
}

ADDRESS_PROBLEM = {
    "Pincode mismatch": {
        "en": "the pincode did not match the address",
        "hinglish": "pincode address se match nahi hua",
        "hi": "पिनकोड पते से मेल नहीं खाया",
        "ta": "பின்கோடு முகவரியுடன் பொருந்தவில்லை",
    },
    "Address incomplete, house number missing": {
        "en": "the house number was missing",
        "hinglish": "house number nahi tha",
        "hi": "मकान नंबर नहीं था",
        "ta": "வீட்டு எண் இல்லை",
    },
    "Could not locate, landmark needed": {
        "en": "the address could not be located",
        "hinglish": "address mil nahi paya",
        "hi": "पता नहीं मिल पाया",
        "ta": "முகவரியை கண்டுபிடிக்க முடியவில்லை",
    },
}
ADDRESS_PROBLEM_DEFAULT = {
    "en": "of a problem with the address",
    "hinglish": "address mein dikkat thi",
    "hi": "पते में समस्या थी",
    "ta": "முகவரியில் சிக்கல் இருந்தது",
}

FIELD_NAMES = {
    "line1": {
        "en": "house/flat number and street",
        "hinglish": "house/flat number aur gali",
        "hi": "मकान/फ्लैट नंबर और गली",
        "ta": "வீடு/பிளாட் எண் மற்றும் தெரு",
    },
    "house_number": {
        "en": "house/flat number",
        "hinglish": "house/flat number",
        "hi": "मकान/फ्लैट नंबर",
        "ta": "வீடு/பிளாட் எண்",
    },
    "landmark": {
        "en": "a nearby landmark",
        "hinglish": "paas ka landmark",
        "hi": "पास का कोई लैंडमार्क",
        "ta": "அருகிலுள்ள அடையாளம்",
    },
    "pincode": {
        "en": "the 6-digit pincode",
        "hinglish": "6 digit pincode",
        "hi": "6 अंकों का पिनकोड",
        "ta": "6 இலக்க பின்கோடு",
    },
}
JOIN = {"en": ", ", "hinglish": ", ", "hi": ", ", "ta": ", "}

SLOT_LABEL = {
    "morning": {
        "en": "morning (9am-12pm)",
        "hinglish": "subah (9-12)",
        "hi": "सुबह (9-12 बजे)",
        "ta": "காலை (9-12)",
    },
    "afternoon": {
        "en": "afternoon (12-4pm)",
        "hinglish": "dopahar (12-4)",
        "hi": "दोपहर (12-4 बजे)",
        "ta": "மதியம் (12-4)",
    },
    "evening": {"en": "evening (4-8pm)", "hinglish": "shaam (4-8)", "hi": "शाम (4-8 बजे)", "ta": "மாலை (4-8)"},
}
WEEKDAY = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hinglish": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
}
MONTH = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hinglish": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": [
        "ஜனவரி",
        "பிப்ரவரி",
        "மார்ச்",
        "ஏப்ரல்",
        "மே",
        "ஜூன்",
        "ஜூலை",
        "ஆகஸ்ட்",
        "செப்டம்பர்",
        "அக்டோபர்",
        "நவம்பர்",
        "டிசம்பர்",
    ],
}


def fmt_date(d: date, lang: str) -> str:
    return f"{WEEKDAY[lang][d.weekday()]} {d.day} {MONTH[lang][d.month - 1]}"


def slot_label(slot: str, lang: str) -> str:
    return SLOT_LABEL[slot][lang]


def render(key: str, lang: str, **values: str) -> str:
    return T[key][lang].format(**values)


def missing_fields(fields: list[str], lang: str) -> str:
    return JOIN[lang].join(FIELD_NAMES[f][lang] for f in fields)
