var CRM_TITLE_PREFIX = "שיעור";
var CRM_WEBHOOK_URL = "https://crm.mottomation.com/api/webhooks/gcal";
var CRM_WEBHOOK_SECRET = PropertiesService.getScriptProperties().getProperty('GCAL_WEBHOOK_SECRET');


var LOOKBACK_MS = 5 * 60 * 1000;   // 5 minutes
var STORE_TTL_DAYS = 60;

var PHONE_RE = /(\+?(?:972|0)[5]\d[\s-]?\d{3}[\s-]?\d{4})/;

function phoneFromDescription(description) {
  if (!description) return null;
  var plain = description.replace(/<[^>]+>/g, '');
  var m = PHONE_RE.exec(plain);
  if (!m) return null;
  return m[1].replace(/[\s-]/g, '');
}

function nameFromTitle(title) {
  if (title.indexOf(' - ') !== -1) return title.split(' - ').pop().trim() || null;
  if (title.indexOf(' with ') !== -1) return title.split(' with ').pop().trim() || null;
  return null;
}

function onCalendarChange() {
  var updatedMin = new Date(Date.now() - LOOKBACK_MS).toISOString();
  console.log("Running at: " + new Date().toISOString());
  console.log("Looking for events updated after: " + updatedMin);

  var result;
  try {
    result = Calendar.Events.list('primary', {
      updatedMin: updatedMin,
      singleEvents: true,
      showDeleted: true,           // must be true to catch cancellations
      conferenceDataVersion: 1     // required to populate conferenceData
    });
  } catch (e) {
    console.log("Calendar API error: " + e.message);
    return;
  }

  var count = result.items ? result.items.length : 0;
  console.log("Events returned: " + count);
  if (count === 0) return;

  var props = PropertiesService.getScriptProperties();
  var store = JSON.parse(props.getProperty('eventStore') || '{}');
  var storeUpdated = false;

  result.items.forEach(function(event) {
    var title = event.summary || '';
    var isCRM = title.indexOf(CRM_TITLE_PREFIX) === 0; // startsWith "שיעור"

    console.log("Event: '" + title + "' | status: " + event.status + " | isCRM: " + isCRM);

    if (!isCRM) return;

    var eventId = event.id;
    var startRaw = event.start ? (event.start.dateTime || event.start.date) : null;
    var currentStatus = event.status; // 'confirmed' or 'cancelled'
    var stored = store[eventId];

    var eventType = null;

    if (currentStatus === 'cancelled') {
      if (!stored || stored.status !== 'cancelled') {
        // Google Appointment Scheduling can transiently mark events as cancelled
        // during its two-phase booking confirmation — re-fetch to verify.
        try {
          var liveEvent = Calendar.Events.get('primary', eventId);
          if (liveEvent.status !== 'cancelled') {
            console.log("Transient cancellation ignored (live: " + liveEvent.status + "): " + eventId);
            return;
          }
        } catch (e) {
          // Event not found = truly deleted, proceed as cancellation
        }
        eventType = 'cancellation';
        console.log("CANCELLATION: " + eventId);
      } else {
        console.log("Already processed cancellation: " + eventId);
        return;
      }
    } else if (!stored) {
      eventType = 'booking';
      // If the booking was created by Tymeslot (student self-booked via link),
      // Tymeslot will fire its own meeting.created webhook to create the CRM lesson.
      // Store the event so we can track future reschedules/cancellations, but skip
      // sending to CRM to avoid double-creating the lesson.
      var extProps = event.extendedProperties || {};
      var createdBy = (extProps.private || {}).createdBy || '';
      if (createdBy === 'tymeslot') {
        console.log("NEW BOOKING (Tymeslot-managed, skipping CRM — Tymeslot webhook will handle): " + eventId);
        store[eventId] = {
          startTime: startRaw,
          status:    currentStatus,
          title:     title,
          updatedAt: new Date().toISOString()
        };
        storeUpdated = true;
        return;
      }
      console.log("NEW BOOKING: " + eventId);
    } else if (stored.startTime !== startRaw) {
      eventType = 'reschedule';
      console.log("RESCHEDULE: " + stored.startTime + " → " + startRaw);
    } else {
      console.log("No meaningful change: " + eventId + " — skipping.");
      return;
    }

    var description = event.description || '';
    var phone = phoneFromDescription(description);
    var attendees = event.attendees || [];
    var guest = attendees.find(function(a) { return !a.organizer && !a.self; });
    var attendeeEmail = guest ? guest.email : null;

    if (!phone && !attendeeEmail && eventType === 'booking') {
      console.log("No phone and no attendee email — skipping booking: " + eventId);
      return;
    }

    var endRaw = event.end ? (event.end.dateTime || event.end.date) : null;
    var duration = 60;
    if (startRaw && endRaw) {
      var diff = new Date(endRaw).getTime() - new Date(startRaw).getTime();
      if (diff > 0) duration = Math.round(diff / 60000);
    }

    var confData = event.conferenceData || {};
    var entryPoints = confData.entryPoints || [];
    var videoEntry = entryPoints.filter(function(e) { return e.entryPointType === 'video'; })[0]
                     || entryPoints[0] || {};
    var conferenceUrl = videoEntry.uri || '';
    var location = event.location || '';
    var descLower = description.toLowerCase();
    var locationLower = location.toLowerCase();
    var isOnline = !!conferenceUrl
      || location.indexOf('http') === 0
      || locationLower.indexOf('zoom') !== -1
      || locationLower.indexOf('meet.google') !== -1
      || locationLower === 'video call'      // Tymeslot placeholder before link is generated
      || title.toLowerCase().indexOf('online') !== -1  // Tymeslot title format: "שיעור online with ..."
      || descLower.indexOf('zoom.us') !== -1
      || descLower.indexOf('meet.google') !== -1;


    var lessonType = description.indexOf('קבוע') !== -1 ? 'recurring' : 'single';
    var startUtc = startRaw ? new Date(startRaw).toISOString() : null;

    // For recurring instances each occurrence shares the same iCalUID, which would cause
    // the backend dedup to skip every occurrence after the first.
    // Use null for recurring instances so the backend falls through to gcal_event_id,
    // which IS unique per occurrence (formatted as baseId_YYYYMMDDTHHMMSSZ).
    // For single (non-recurring) events, still derive from iCalUID to match Tymeslot's
    // booking webhook idempotency key when both webhooks fire for the same booking.
    var isRecurringInstance = !!event.recurringEventId || /_.+T\d{6}Z$/.test(eventId);
    var tymeslotUid = (!isRecurringInstance && event.iCalUID)
      ? event.iCalUID.replace(/@google\.com$/, '')
      : null;

    var payload = {
      event_type:     eventType,
      gcal_event_id:  eventId,
      tymeslot_uid:   tymeslotUid,
      phone:          phone || '',
      attendee_email: attendeeEmail || null,
      student_name:   nameFromTitle(title),
      start_time:    startUtc,
      old_start_time: (eventType === 'reschedule' && stored) ? stored.startTime : null,
      duration:      duration,
      lesson_type:   lessonType,
      location:      isOnline ? 'online' : 'in_person',
      zoom_url:      conferenceUrl || null
    };

    console.log("Sending to CRM: " + JSON.stringify(payload));

    try {
      var resp = UrlFetchApp.fetch(CRM_WEBHOOK_URL, {
        method: 'post',
        contentType: 'application/json',
        headers: { 'x-gcal-secret': CRM_WEBHOOK_SECRET },
        payload: JSON.stringify(payload)
      });
      console.log("CRM response: " + resp.getResponseCode() + " | " + resp.getContentText());
    } catch (e) {
      console.log("Webhook error: " + e.message);
      return; // don't update store if POST failed
    }

    store[eventId] = {
      startTime: startRaw,
      status:    currentStatus,
      title:     title,
      updatedAt: new Date().toISOString()
    };
    storeUpdated = true;
  });

  if (storeUpdated) {
    var cutoff = new Date(Date.now() - STORE_TTL_DAYS * 86400000).toISOString();
    Object.keys(store).forEach(function(id) {
      if (store[id].updatedAt < cutoff) {
        delete store[id];
        console.log("Cleaned old entry: " + id);
      }
    });
    props.setProperty('eventStore', JSON.stringify(store));
    console.log("Store saved. Tracked events: " + Object.keys(store).length);
  }
}

// Run once to reset the store during testing
function clearStore() {
  PropertiesService.getScriptProperties().deleteProperty('eventStore');
  console.log("Store cleared.");
}

// Run once to pre-load existing future events so the first trigger run
// doesn't treat them all as new bookings.
function initStore() {
  var now = new Date();
  var future = new Date(now.getTime() + 60 * 24 * 60 * 60 * 1000); // 60 days ahead

  var events = CalendarApp.getDefaultCalendar().getEvents(now, future);
  var props = PropertiesService.getScriptProperties();
  var store = {};

  events.forEach(function(event) {
    var isCRM = event.getTitle().indexOf(CRM_TITLE_PREFIX) === 0;
    if (isCRM) {
      var eventId = event.getId().replace(/@google\.com$/, '');
      store[eventId] = {
        startTime: event.getStartTime().toISOString(),
        status:    'confirmed',
        title:     event.getTitle(),
        updatedAt: new Date().toISOString()
      };
      console.log("Pre-loaded: " + event.getTitle() + " on " + event.getStartTime());
    }
  });

  props.setProperty('eventStore', JSON.stringify(store));
  console.log("Init complete. Pre-loaded " + Object.keys(store).length + " events.");
}
