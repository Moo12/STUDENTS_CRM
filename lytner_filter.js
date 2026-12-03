const text = $input.first().json.body.data.message.conversation;
if (!text) return [];

// Pattern 1: "הנה הפרטים של NAME (כיתה GRADE)" / "הורה: NAME | PHONE"
const p1Student = text.match(/הנה הפרטים של (.+?) \(כיתה (.+?)\)/);
const p1Parent  = text.match(/הורה: (.+?) \| (\d+)/);

// Pattern 2: "תלמיד: NAME" with separate grade / phone / parent name lines
const p2Student = text.match(/תלמיד: (.+)/);
const p2Grade   = text.match(/כיתה: (?:כיתה )?(.+)/);
const p2Phone   = text.match(/טלפון הורה: ([\d\-]+)/);
const p2Parent  = text.match(/שם הורה: (.+)/);

// Pattern 3: emoji-prefixed "שם: NAME" / "הורה: PARENT" / "טלפון הורה: PHONE"
const p3Student = text.match(/שם: (.+)/);
const p3Parent  = text.match(/(?<!טלפון )הורה: (.+)/);

// Shared fields (same label in all patterns)
const subjectMatch = text.match(/מקצוע: (.+)/);
const addressMatch = text.match(/כתובת: (.+)/);
const notesMatch   = text.match(/הערות: (.+)/);

let studentName, grade, parentName, rawPhone;

if (p1Student && p1Parent) {
  studentName = p1Student[1].trim();
  grade       = p1Student[2].trim();
  parentName  = p1Parent[1].trim();
  rawPhone    = p1Parent[2].trim();
} else if (p2Student && p2Phone && p2Parent) {
  studentName = p2Student[1].trim();
  grade       = p2Grade ? p2Grade[1].trim() : null;
  parentName  = p2Parent[1].trim();
  rawPhone    = p2Phone[1].trim();
} else if (p3Student && p2Phone && p3Parent) {
  studentName = p3Student[1].trim();
  grade       = p2Grade ? p2Grade[1].trim() : null;
  parentName  = p3Parent[1].trim();
  rawPhone    = p2Phone[1].trim();
} else {
  return [];
}

// Normalize to E.164: handles 05XXXXXXXX, 972XXXXXXXXX, 00972XXXXXXXXX
function normalizePhone(raw) {
  const d = raw.replace(/\D/g, '').replace(/^00/, '');
  if (d.startsWith('0')) return '+972' + d.slice(1);
  if (d.startsWith('972')) return '+' + d;
  return '+' + d;
}

const phone_e164  = normalizePhone(rawPhone);
const rawNotes    = notesMatch ? notesMatch[1].trim() : null;
const notes       = (rawNotes && rawNotes !== '-') ? rawNotes : null;
const lesson_type = (notes && notes.includes('אונליין')) ? 'online' : 'in_person';
// Strip WhatsApp bold asterisks (*text*) from address
const address     = addressMatch ? addressMatch[1].trim().replace(/\*/g, '') : null;

return [{
  json: {
    source: 'lytner',
    event: 'new_lead',
    payload: {
      external_lead_id: null,
      parent: {
        name: parentName,
        phone: phone_e164,
        email: null,
      },
      student: {
        name: studentName,
        grade: grade,
        subject: subjectMatch ? subjectMatch[1].trim() : null,
        address: address,
        notes: notes,
        lesson_type: lesson_type,
        custom_metadata: { raw_whatsapp_text: text },
      },
    },
  },
}];
