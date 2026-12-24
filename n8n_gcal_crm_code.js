// Paste this into the n8n Code node ("Build CRM Payload").
//
// SKIP condition: if the description contains no Israeli phone number this is
// not a CRM lesson event — returning [] stops the execution cleanly.
//
// Convention for dashboard meetings you want synced to CRM:
//   Title:       שיעור [anything] - [student name]   e.g. "שיעור online - דן כהן"
//   Description: [phone] [optional keywords]          e.g. "0522574817 קבוע"
//
// Keywords in description:
//   "קבוע"  → lesson_type = "recurring"   (default: "single")

const PHONE_RE = /(\+?(?:972|0)[5]\d[\s-]?\d{3}[\s-]?\d{4})/;

const event = $json;
const title       = event.summary     || '';
const description = event.description || '';

// Stop if no phone found — not a CRM lesson
const phoneMatch = PHONE_RE.exec(description);
if (!phoneMatch) return [];

const rawPhone = phoneMatch[1].replace(/[\s-]/g, '');

// Extract student name from title: "שיעור X - Name" → "Name"
function nameFromTitle(t) {
  if (t.indexOf(' - ') !== -1) return t.split(' - ').pop().trim();
  if (t.indexOf(' with ') !== -1) return t.split(' with ').pop().trim();
  return null;
}

// lesson_type: "קבוע" in description → recurring
const lesson_type = description.indexOf('קבוע') !== -1 ? 'recurring' : 'single';

// location: conference data or URL in location field → online
const location      = event.location || '';
const confData      = event.conferenceData || {};
const entryPoints   = confData.entryPoints || [];
const videoEntry    = entryPoints.find(function(e) { return e.entryPointType === 'video'; })
                      || entryPoints[0] || {};
const conferenceUrl = videoEntry.uri || '';
const isOnline      = !!conferenceUrl
  || location.indexOf('http') === 0
  || location.toLowerCase().indexOf('zoom') !== -1
  || location.toLowerCase().indexOf('meet.google') !== -1;

// Duration in minutes
const startRaw = ((event.start) || {}).dateTime || ((event.start) || {}).date;
const endRaw   = ((event.end)   || {}).dateTime || ((event.end)   || {}).date;
let duration = 60;
if (startRaw && endRaw) {
  const diff = new Date(endRaw).getTime() - new Date(startRaw).getTime();
  if (diff > 0) duration = Math.round(diff / 60000);
}

const startUtc = startRaw ? new Date(startRaw).toISOString() : null;

return [{
  json: {
    phone:        rawPhone,
    student_name: nameFromTitle(title),
    start_time:   startUtc,
    duration:     duration,
    lesson_type:  lesson_type,
    location:     isOnline ? 'online' : 'in_person',
    gcal_event_id: event.id,
    zoom_url:     conferenceUrl || null,
  }
}];
