// Paste this into the n8n Code node ("Prepare WhatsApp Message").
// This node only prepares the data — the Send WhatsApp HTTP node sends it.

const body = $json.body;
const event = body.event || '';

// Real Tymeslot payload: body.data.meeting
const data = body.data || {};
const meeting = data.meeting || {};
const attendee = meeting.attendee || {};

// Phone: prefer attendee.phone, fall back to custom_field_answers
let studentPhone = attendee.phone || '';
if (!studentPhone) {
  const cfAnswers = attendee.custom_field_answers || [];
  const pf = cfAnswers.find(function(a) { return a.type === 'phone'; });
  if (pf) { studentPhone = pf.value || ''; }
}

// Date/time
const bookingStartTime = meeting.start_time ? new Date(meeting.start_time) : null;
let dateStr = 'לא ידוע';
let timeStr = '';
if (bookingStartTime && !isNaN(bookingStartTime)) {
  dateStr = bookingStartTime.toLocaleDateString('he-IL', {
    timeZone: 'Asia/Jerusalem', weekday: 'long', day: 'numeric', month: 'long',
  });
  timeStr = bookingStartTime.toLocaleTimeString('he-IL', {
    timeZone: 'Asia/Jerusalem', hour: '2-digit', minute: '2-digit',
  });
}

// meeting_type is a plain string in Tymeslot (e.g. "שיעור online")
const meetingTypeStr = typeof meeting.meeting_type === 'string'
  ? meeting.meeting_type
  : ((meeting.meeting_type && meeting.meeting_type.slug) || '');

const isOnline = meetingTypeStr.indexOf('online') !== -1 || meetingTypeStr.indexOf('אונליין') !== -1;
const isRecurring = meetingTypeStr.indexOf('קבוע') !== -1;
const isSeries = !!data.series || event === 'meeting.series_requested';

const typeStr = (isRecurring ? 'קבוע' : 'חד פעמי') + ' | ' + (isOnline ? 'אונליין' : 'פרונטלי');
const studentName = attendee.name || 'לא ידוע';

const lines = [];
lines.push('בקשת הזמנה חדשה' + (isSeries ? ' (סדרה)' : '') + '!');
lines.push('שם: ' + studentName);
if (studentPhone) { lines.push('טלפון: ' + studentPhone); }
lines.push('תאריך: ' + dateStr + (timeStr ? ' בשעה ' + timeStr : ''));
lines.push('סוג: ' + typeStr);
const msg = lines.join('\n');

return [{ json: { phone: 972522574817, message: msg } }];
