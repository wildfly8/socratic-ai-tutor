import { describe, expect, it } from 'vitest';
import { FACILITATOR_LOST_AFTER_S } from '../../../src/console/logic/constants';
import { answeredAlerts, childStatus, completeView, facilitatorAlive, heartbeatAge, mergePatch, openAlerts, rosterRows, severityOf } from '../../../src/console/logic/view';
import { alert, classInfo, member, room, view } from '../support/data';

describe('putting the view together', () => {
  it('is complete only when every part has come', () => {
    const v = view();
    const { alerts, ...partial } = v;
    expect(completeView(partial)).toBeNull();
    expect(completeView({ ...partial, alerts })).toEqual(v);
    for (const key of ['class', 'teachers', 'rooms', 'alerts', 'facilitator'] as const) {
      const { [key]: _gone, ...without } = v;
      expect(completeView(without), key).toBeNull();
    }
  });
  it('lets a part that came replace the part held, and keeps the others', () => {
    const held = { alerts: [alert('a', 'handed_back')], facilitator: view().facilitator };
    const next = mergePatch(held, { alerts: [] });
    expect(next.alerts).toEqual([]);
    expect(next.facilitator).toBe(held.facilitator);
  });
});

describe('the facilitator', () => {
  it('ages by the time since the view came', () => {
    expect(heartbeatAge(view({ facilitator: { alive: true, heartbeat_age_s: 2 } }), 5)).toBe(7);
    expect(heartbeatAge(view({ facilitator: { alive: true, heartbeat_age_s: 2 } }), -5)).toBe(2);
  });
  it('is in the room until the server says it is not or its heartbeat is older than R', () => {
    const at = (age: number, alive = true) => view({ facilitator: { alive, heartbeat_age_s: age } });
    expect(facilitatorAlive(at(0), 0)).toBe(true);
    expect(facilitatorAlive(at(FACILITATOR_LOST_AFTER_S), 0)).toBe(true);
    expect(facilitatorAlive(at(FACILITATOR_LOST_AFTER_S + 1), 0)).toBe(false);
    expect(facilitatorAlive(at(10), 5)).toBe(true);
    expect(facilitatorAlive(at(10), 6)).toBe(false);
    expect(facilitatorAlive(at(0, false), 0)).toBe(false);
  });
  it('is not missed before the class starts or after it ends', () => {
    const gone = { alive: false, heartbeat_age_s: 99 };
    expect(facilitatorAlive(view({ facilitator: gone, class: classInfo({ status: 'Open' }) }), 0)).toBe(true);
    expect(facilitatorAlive(view({ facilitator: gone, class: classInfo({ status: 'Ended' }) }), 0)).toBe(true);
    expect(facilitatorAlive(view({ facilitator: gone, class: classInfo({ status: 'Closing' }) }), 0)).toBe(false);
    expect(facilitatorAlive(view({ facilitator: gone, class: classInfo({ status: 'Running' }) }), 0)).toBe(false);
  });
});

describe('alerts', () => {
  it('are critical for a safety hold, a lost breakout and a lost facilitator, and a notice for the rest', () => {
    expect(severityOf('safety_hold')).toBe('critical');
    expect(severityOf('breakout_ack_lost')).toBe('critical');
    expect(severityOf('facilitator_lost')).toBe('critical');
    expect(severityOf('handed_back')).toBe('notice');
    expect(severityOf('other')).toBe('notice');
  });
  it('stay open until acknowledged by the server or by this console', () => {
    const v = view({ alerts: [alert('a', 'handed_back'), alert('b', 'handed_back', { acknowledged: true }), alert('c', 'handed_back')] });
    expect(openAlerts(v, new Set()).map((a) => a.id).sort()).toEqual(['a', 'c']);
    expect(openAlerts(v, new Set(['a'])).map((a) => a.id)).toEqual(['c']);
    expect(answeredAlerts(v, new Set(['a'])).map((a) => a.id).sort()).toEqual(['a', 'b']);
  });
  it('come critical first and then newest first', () => {
    const v = view({
      alerts: [
        alert('old', 'handed_back', { at: '2026-12-02T10:00:00-08:00' }),
        alert('new', 'handed_back', { at: '2026-12-02T10:30:00-08:00' }),
        alert('crit', 'safety_hold', { at: '2026-12-02T09:00:00-08:00' }),
      ],
    });
    expect(openAlerts(v, new Set()).map((a) => a.id)).toEqual(['crit', 'new', 'old']);
    expect(answeredAlerts(view({ alerts: v.alerts.map((a) => ({ ...a, acknowledged: true })) }), new Set()).map((a) => a.id)).toEqual(['new', 'old', 'crit']);
  });
});

describe('the roster', () => {
  it('says what each child is: away, released, not eligible, or ready, in that order of precedence', () => {
    expect(childStatus(member('c', 'x'))).toBe('ready');
    expect(childStatus(member('c', 'x', { present: false }))).toBe('away');
    expect(childStatus(member('c', 'x', { present: false, released: true, eligible: false }))).toBe('away');
    expect(childStatus(member('c', 'x', { released: true, eligible: false }))).toBe('released');
    expect(childStatus(member('c', 'x', { eligible: false }))).toBe('notEligible');
  });
  it('lists the children of every room with their room, and marks the one who has the floor', () => {
    const v = view({
      rooms: [
        room('main', { members: [member('c1', 'Ji-woo'), member('c3', 'Ha-eun')], floor: { holder: 'Child', nickname: 'Ji-woo', since_s: 1 } }),
        room('b1', { members: [member('c2', 'Min-seo')], floor: { holder: 'Lumi', nickname: 'Min-seo', since_s: 1 } }),
      ],
    });
    const rows = rosterRows(v);
    expect(rows.map((r) => [r.member.id, r.room.id, r.hasFloor])).toEqual([['c1', 'main', true], ['c3', 'main', false], ['c2', 'b1', false]]);
    const held = view({ rooms: [room('main', { members: [member('c1', 'Ji-woo')], floor: { holder: 'Teacher', nickname: 'Ji-woo', since_s: 1 } })] });
    expect(rosterRows(held)[0]?.hasFloor).toBe(false); // the floor is a child's only when a child holds it
  });
});
