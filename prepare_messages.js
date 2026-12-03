// n8n splits array responses into separate items — use $input.all()
const items = $input.all();

// empty → unknown phone, nothing to log
if (!items || items.length === 0) return [];

// original webhook payload
const wd = $('Webhook').first().json.body.data;

// skip group chats
if (wd.key.remoteJid.endsWith('@g.us')) return [];

const direction = wd.key.fromMe ? 'outbound' : 'inbound';
const body = wd.message?.conversation
  || wd.message?.extendedTextMessage?.text
  || '[קובץ מדיה]';
const sentAt = new Date(wd.messageTimestamp * 1000).toISOString();
const messageId = wd.key.id;

// remoteJid is always the external party (sender for inbound, recipient for outbound)
const contactPhone = '+' + wd.key.remoteJid.split('@')[0];

// one output item per student (parent may have multiple children)
return items.map(item => ({
  json: {
    student_id: item.json.student.id,
    direction,
    body,
    sent_at: sentAt,
    contact_phone: contactPhone,
    // unique per student so dedup works when parent has >1 child
    whatsapp_message_id: messageId + '_' + item.json.student.id,
  }
}));
