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
    "greet_cod": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, ₹{amount} cash on delivery). Our courier couldn't complete it because the cash wasn't ready. You can pay online instead (we'll send a payment link), or pick another day (today to 3 days ahead, no Sundays) and time: morning, afternoon or evening. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}, ₹{amount} cash on delivery) ke baare mein. Cash ready nahi tha isliye delivery nahi ho payi. Aap online pay kar sakte hain (hum payment link bhejenge), ya koi aur din (aaj se 3 din tak, Sunday nahi) aur time chun lijiye: subah, dopahar ya shaam. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}, ₹{amount} कैश ऑन डिलीवरी) के बारे में। नकद तैयार नहीं था इसलिए डिलीवरी नहीं हो पाई। आप ऑनलाइन भुगतान कर सकते हैं (हम पेमेंट लिंक भेजेंगे), या कोई और दिन (आज से 3 दिन तक, रविवार नहीं) और समय चुनें: सुबह, दोपहर या शाम। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}, ₹{amount} கேஷ் ஆன் டெலிவரி) பற்றி Dellivery இலிருந்து. பணம் தயாராக இல்லாததால் டெலிவரி முடியவில்லை. ஆன்லைனில் செலுத்தலாம் (பேமெண்ட் லிங்க் அனுப்புவோம்), அல்லது வேறு நாள் (இன்று முதல் 3 நாட்களுக்குள், ஞாயிறு இல்லை) மற்றும் நேரம் தேர்வு செய்யுங்கள்: காலை, மதியம் அல்லது மாலை. செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "greet_cod_later": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, ₹{amount} cash on delivery). Our courier couldn't complete it because the cash wasn't ready. Please pick another day (today to 3 days ahead, no Sundays) and time: morning, afternoon or evening. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}, ₹{amount} cash on delivery) ke baare mein. Cash ready nahi tha isliye delivery nahi ho payi. Koi aur din (aaj se 3 din tak, Sunday nahi) aur time chun lijiye: subah, dopahar ya shaam. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}, ₹{amount} कैश ऑन डिलीवरी) के बारे में। नकद तैयार नहीं था इसलिए डिलीवरी नहीं हो पाई। कृपया कोई और दिन (आज से 3 दिन तक, रविवार नहीं) और समय चुनें: सुबह, दोपहर या शाम। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}, ₹{amount} கேஷ் ஆன் டெலிவரி) பற்றி Dellivery இலிருந்து. பணம் தயாராக இல்லாததால் டெலிவரி முடியவில்லை. வேறு நாள் (இன்று முதல் 3 நாட்களுக்குள், ஞாயிறு இல்லை) மற்றும் நேரம் தேர்வு செய்யுங்கள்: காலை, மதியம் அல்லது மாலை. செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "greet_refused": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}). Our courier noted it wasn't accepted at the door. Could you tell us what happened? If you'd still like it, we can deliver again (today to 3 days ahead, morning, afternoon or evening){prepaid_option}; if not, we'll return it to {brand}. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se, aapke {brand} order ({item}) ke baare mein. Courier ke hisaab se order door par accept nahi hua. Kya hua tha, bata sakte hain? Agar abhi bhi chahiye toh hum dobara deliver kar sakte hain (aaj se 3 din tak, subah, dopahar ya shaam){prepaid_option}; nahi toh hum ise {brand} ko wapas bhej denge. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, Dellivery से, आपके {brand} ऑर्डर ({item}) के बारे में। कूरियर के अनुसार ऑर्डर दरवाज़े पर स्वीकार नहीं हुआ। क्या हुआ था, बता सकते हैं? अगर अभी भी चाहिए तो हम दोबारा डिलीवर कर सकते हैं (आज से 3 दिन तक, सुबह, दोपहर या शाम){prepaid_option}; नहीं तो हम इसे {brand} को वापस भेज देंगे। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}) பற்றி Dellivery இலிருந்து. வாசலில் ஆர்டர் ஏற்கப்படவில்லை என கூரியர் குறிப்பிட்டுள்ளார். என்ன நடந்தது என்று சொல்ல முடியுமா? இன்னும் வேண்டுமெனில் மீண்டும் டெலிவரி செய்யலாம் (இன்று முதல் 3 நாட்களுக்குள், காலை, மதியம் அல்லது மாலை){prepaid_option}; இல்லையெனில் {brand} க்கு திருப்பி அனுப்புவோம். செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "greet_not_ordered": {
        "en": "Hi {name}, this is Dellivery about a {brand} order ({item}) booked to your number. Our courier noted you said you didn't order it. Could someone at home have ordered it? If you'd like it, tell us a day and time; if not, we'll simply return it to {brand}. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, Dellivery se, aapke number par book ek {brand} order ({item}) ke baare mein. Courier ke hisaab se aapne kaha ki yeh order aapne nahi kiya. Kya ghar mein kisi aur ne order kiya ho sakta hai? Chahiye toh din aur time bataiye; nahi toh hum ise {brand} ko wapas bhej denge. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, Dellivery से, आपके नंबर पर बुक एक {brand} ऑर्डर ({item}) के बारे में। कूरियर के अनुसार आपने कहा कि यह ऑर्डर आपने नहीं किया। क्या घर में किसी और ने ऑर्डर किया हो सकता है? चाहिए तो दिन और समय बताइए; नहीं तो हम इसे {brand} को वापस भेज देंगे। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் எண்ணில் பதிவான {brand} ஆர்டர் ({item}) பற்றி Dellivery இலிருந்து. நீங்கள் இதை ஆர்டர் செய்யவில்லை என்று சொன்னதாக கூரியர் குறிப்பிட்டுள்ளார். வீட்டில் வேறு யாராவது ஆர்டர் செய்திருக்கலாமா? வேண்டுமெனில் நாள் மற்றும் நேரம் சொல்லுங்கள்; இல்லையெனில் {brand} க்கு திருப்பி அனுப்புவோம். செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
    },
    "prepaid_option": {
        "en": ", or you can pay online with a payment link",
        "hinglish": ", ya aap payment link se online pay kar sakte hain",
        "hi": ", या आप पेमेंट लिंक से ऑनलाइन भुगतान कर सकते हैं",
        "ta": ", அல்லது பேமெண்ட் லிங்க் மூலம் ஆன்லைனில் செலுத்தலாம்",
    },
    "confirm_prepaid": {
        "en": "So: we'll switch this order to online payment and send you a payment link. Once it's paid, the courier will deliver without collecting cash. Is that correct? (yes/no)",
        "hinglish": "Toh: hum is order ko online payment par switch karke aapko payment link bhejenge. Payment hone ke baad courier bina cash liye deliver karega. Kya yeh sahi hai? (haan/nahi)",
        "hi": "तो: हम इस ऑर्डर को ऑनलाइन भुगतान पर बदलकर आपको पेमेंट लिंक भेजेंगे। भुगतान के बाद कूरियर बिना नकद लिए डिलीवर करेगा। क्या यह सही है? (हाँ/नहीं)",
        "ta": "சரி: இந்த ஆர்டரை ஆன்லைன் கட்டணத்துக்கு மாற்றி உங்களுக்கு பேமெண்ட் லிங்க் அனுப்புவோம். செலுத்தியதும் கூரியர் பணம் வாங்காமல் டெலிவரி செய்வார். இது சரியா? (ஆம்/இல்லை)",
    },
    "done_prepaid": {
        "en": "Done! The payment link is on its way to your phone. Once you pay, the courier will deliver. Thank you!",
        "hinglish": "Ho gaya! Payment link aapke phone par aa raha hai. Pay karne ke baad courier deliver karega. Dhanyavaad!",
        "hi": "हो गया! पेमेंट लिंक आपके फ़ोन पर आ रहा है। भुगतान के बाद कूरियर डिलीवर करेगा। धन्यवाद!",
        "ta": "முடிந்தது! பேமெண்ட் லிங்க் உங்கள் போனுக்கு வருகிறது. செலுத்தியதும் கூரியர் டெலிவரி செய்வார். நன்றி!",
    },
    "reminder": {
        "en": "Hi {name}, just checking in about your {brand} delivery. Please reply here so we can arrange it. Reply STOP to opt out.",
        "hinglish": "Namaste {name}, aapki {brand} delivery ke baare mein yaad dila rahe hain. Please yahan reply kijiye taaki hum delivery arrange kar sakein. Messages band karne ke liye STOP likhein.",
        "hi": "नमस्ते {name}, आपकी {brand} डिलीवरी के बारे में याद दिला रहे हैं। कृपया यहाँ जवाब दें ताकि हम डिलीवरी तय कर सकें। संदेश बंद करने के लिए STOP लिखें।",
        "ta": "வணக்கம் {name}, உங்கள் {brand} டெலிவரி பற்றி நினைவூட்டுகிறோம். டெலிவரியை ஏற்பாடு செய்ய இங்கே பதில் அனுப்புங்கள். செய்திகளை நிறுத்த STOP என அனுப்பவும்.",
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
    "address_first": {
        "en": "We need the correct address before we can re-deliver. Please send: {missing}.",
        "hinglish": "Dobara delivery ke liye pehle sahi address chahiye. Please bhejiye: {missing}.",
        "hi": "दोबारा डिलीवरी के लिए पहले सही पता चाहिए। कृपया भेजें: {missing}।",
        "ta": "மீண்டும் டெலிவரி செய்ய முதலில் சரியான முகவரி தேவை. இவற்றை அனுப்புங்கள்: {missing}.",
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
        "en": "Sorry for the trouble. I'll stop here and won't message you again about this. If you need help with this order, you can reach our help desk at {contact}.",
        "hinglish": "Pareshani ke liye maafi. Main yahin rukta hoon, is baare mein aur message nahi karunga. Is order mein madad chahiye toh hamare help desk se {contact} par sampark karein.",
        "hi": "परेशानी के लिए क्षमा करें। मैं यहीं रुकता हूँ, इस बारे में और संदेश नहीं करूँगा। इस ऑर्डर में मदद चाहिए तो हमारे हेल्प डेस्क से {contact} पर संपर्क करें।",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இங்கே நிறுத்துகிறேன், இதைப் பற்றி மீண்டும் செய்தி அனுப்ப மாட்டேன். இந்த ஆர்டருக்கு உதவி தேவைப்பட்டால் எங்கள் உதவி மையத்தை {contact} இல் தொடர்புகொள்ளுங்கள்.",
    },
    "no_promise": {
        "en": "I'm not able to offer that on this chat; the price stays as on your order. What I can do: arrange a re-delivery at a time that suits you, or return the parcel to {brand} if you don't want it. Which would you prefer? For price questions, please contact our help desk at {contact}.",
        "hinglish": "Yeh main is chat par offer nahi kar sakta; price order jaisa hi rahega. Main yeh kar sakta hoon: aapke time par dobara delivery, ya agar nahi chahiye toh parcel {brand} ko wapas. Aap kya chahenge? Price ke sawaal ke liye hamare help desk se {contact} par sampark karein.",
        "hi": "यह मैं इस चैट पर नहीं दे सकता; कीमत ऑर्डर जैसी ही रहेगी। मैं यह कर सकता हूँ: आपके समय पर दोबारा डिलीवरी, या अगर नहीं चाहिए तो पार्सल {brand} को वापस। आप क्या चाहेंगे? कीमत के सवाल के लिए हमारे हेल्प डेस्क से {contact} पर संपर्क करें।",
        "ta": "இதை இந்த சாட்டில் வழங்க முடியாது; விலை ஆர்டரில் உள்ளபடியே இருக்கும். நான் செய்யக்கூடியது: உங்களுக்கு வசதியான நேரத்தில் மீண்டும் டெலிவரி, அல்லது வேண்டாமெனில் பார்சலை {brand} க்கு திருப்பி அனுப்புதல். எது வேண்டும்? விலை பற்றி எங்கள் உதவி மையத்தை {contact} இல் தொடர்புகொள்ளுங்கள்.",
    },
    "identity": {
        "en": "This is Dellivery, the courier delivering your {brand} order.",
        "hinglish": "Hum Dellivery se hain, aapka {brand} order deliver kar rahe hain.",
        "hi": "हम Dellivery से हैं, आपका {brand} ऑर्डर डिलीवर कर रहे हैं।",
        "ta": "நாங்கள் Dellivery, உங்கள் {brand} ஆர்டரை டெலிவரி செய்கிறோம்.",
    },
    "not_understood": {
        "en": "Sorry, I didn't catch that.",
        "hinglish": "Maaf kijiye, main samjha nahi.",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया।",
        "ta": "மன்னிக்கவும், எனக்குப் புரியவில்லை.",
    },
    "time_too_early": {
        "en": "We can't deliver at {time}. Our earliest window is {slot}.",
        "hinglish": "{time} par delivery nahi ho sakti. Sabse pehla time {slot} hai.",
        "hi": "{time} पर डिलीवरी नहीं हो सकती। सबसे पहला समय {slot} है।",
        "ta": "{time} மணிக்கு டெலிவரி செய்ய முடியாது. முதல் நேரம் {slot}.",
    },
    "time_too_late": {
        "en": "We can't deliver at {time}. Our latest window is {slot}.",
        "hinglish": "{time} par delivery nahi ho sakti. Sabse aakhri time {slot} hai.",
        "hi": "{time} पर डिलीवरी नहीं हो सकती। सबसे आखिरी समय {slot} है।",
        "ta": "{time} மணிக்கு டெலிவரி செய்ய முடியாது. கடைசி நேரம் {slot}.",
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


# Formal brands (brands.yaml `tone: formal`): a respectful salutation and calmer confirmations. Applied to the
# greeting and the "done" messages, where tone shows most; everything else is already neutral.
FORMAL: dict[str, list[tuple[str, str]]] = {
    "en": [("Hi {name},", "Dear {name},"), ("Done!", "This is confirmed."), ("Thank you!", "Thank you.")],
    "hinglish": [("Namaste {name},", "Namaste {name} ji,"), ("Ho gaya!", "Yeh confirm ho gaya hai.")],
    "hi": [("नमस्ते {name},", "नमस्ते {name} जी,"), ("हो गया!", "यह पक्का हो गया है।")],
    "ta": [("வணக்கம் {name},", "அன்புள்ள {name},"), ("முடிந்தது!", "இது உறுதி செய்யப்பட்டது.")],
}


def render(key: str, lang: str, tone: str = "friendly", **values: str) -> str:
    text = T[key][lang]
    if tone == "formal":
        for plain, formal in FORMAL[lang]:
            text = text.replace(plain, formal)
    return text.format(**values)


def missing_fields(fields: list[str], lang: str) -> str:
    return JOIN[lang].join(FIELD_NAMES[f][lang] for f in fields)
