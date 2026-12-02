// @vitest-environment jsdom
import { act, cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/console/api/client';
import { en, format, ko } from '../../../src/console/i18n/messages';
import { alert, classInfo, member, room, view, wire } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountConsole, say, sayView, settle, tick } from '../support/render';

afterEach(cleanup);
const text = (id: string): string => screen.getByTestId(id).textContent ?? '';
const disabled = (id: string): boolean => screen.getByTestId(id).getAttribute('aria-disabled') === 'true';

describe('opening the console', () => {
  it('goes straight to the only class of the teacher and says it is waiting for its view', async () => {
    const m = await mountConsole({ view: null });
    expect(m.location.hash).toBe('#/classes/class-1');
    expect(screen.getByTestId('waiting-view').textContent).toBe(ko.waitingForView);
    expect(m.api.opened).toBe(1);
  });
  it('lets the teacher choose when they run several classes, and opens the one chosen', async () => {
    const m = await mountConsole({ hash: '', classes: ['class-1', 'class-2'], view: null });
    expect(screen.getByTestId('chooser')).toBeTruthy();
    expect(screen.getByTestId('class-class-2').getAttribute('href')).toBe('#/classes/class-2');
    expect(m.api.opened).toBe(0);
    act(() => m.location.setHash('#/classes/class-2'));
    await settle();
    expect(m.api.opened).toBe(1);
  });
  it('says there is no class when the teacher runs none', async () => {
    await mountConsole({ hash: '', classes: [], view: null });
    expect(text('no-classes')).toBe(ko.noClasses);
  });
  it('answers a class that is not theirs as it would a class that is not there', async () => {
    const m = await mountConsole({ hash: '#/classes/class-9', view: null });
    expect(text('class-not-found')).toContain(ko.classNotFound);
    expect(m.api.opened).toBe(0);
  });
  it('says so when the class is not found by the server either', async () => {
    const api = new FakeApi();
    api.openError = new ApiError(404, 'not_found');
    await mountConsole({ api, view: null });
    expect(screen.getByTestId('class-not-found')).toBeTruthy();
  });
  it('shows the sign-in notice when there is no session, and again when it ends in the middle of a class', async () => {
    const api = new FakeApi();
    api.signedIn = false;
    await mountConsole({ api, view: null });
    expect(text('signed-out')).toContain(ko.signedOutTitle);
    const second = new FakeApi();
    second.openError = new ApiError(401, 'unauthenticated');
    await mountConsole({ api: second, view: null });
    expect(screen.getAllByTestId('signed-out').length).toBeGreaterThan(0);
  });
  it('shows a failure to reach the server with a way to try again', async () => {
    const api = new FakeApi();
    api.me = () => Promise.reject(new ApiError(0, 'network'));
    await mountConsole({ api, view: null });
    expect(text('load-failed')).toContain(ko.error_network);
  });
  it('sets the language of the page and a title, Korean first, and English on request', async () => {
    const m = await mountConsole();
    expect(m.page.documentElement.lang).toBe('ko');
    expect(m.page.title).toBe(`${ko.consoleTitle} · ${ko.appName}`);
    fireEvent.click(screen.getByTestId('lang-en'));
    expect(m.page.documentElement.lang).toBe('en');
    expect(screen.getByTestId('lang-en').getAttribute('aria-pressed')).toBe('true');
    expect(text('class-status')).toBe(en.status_Running);
  });
  it('marks every text as a draft and says that no child’s words are shown', async () => {
    await mountConsole();
    expect(text('draft-banner')).toContain(ko.draftBanner);
    expect(text('privacy-note')).toBe(ko.privacyNote);
  });
});

describe('what the teacher sees', () => {
  it('shows the class, the step, its time and the time left', async () => {
    await mountConsole();
    expect(text('class-status')).toBe(ko.status_Running);
    expect(text('phase-line')).toContain(format(ko.phaseLine, { n: 2, kind: ko.phaseKind_Activity }));
    expect(text('phase-time')).toBe(format(ko.phaseTime, { elapsed: '6:50', budget: '10:00' }));
    expect(text('remaining')).toBe(format(ko.remaining, { time: '24:40' }));
  });
  it('lets the on-screen clocks run between messages', async () => {
    const m = await mountConsole();
    await tick(m.clock, 5000);
    expect(text('phase-time')).toBe(format(ko.phaseTime, { elapsed: '6:55', budget: '10:00' }));
    expect(text('remaining')).toBe(format(ko.remaining, { time: '24:35' }));
  });
  it('never shows a time below zero', async () => {
    const m = await mountConsole({ view: view({ class: classInfo({ remaining_s: 3 }) }) });
    await tick(m.clock, 10_000);
    expect(text('remaining')).toBe(format(ko.remaining, { time: '0:00' }));
  });
  it('shows how the class ended, and no time left', async () => {
    await mountConsole({ view: view({ class: classInfo({ status: 'Ended', ended_reason: 'TeacherEnded' }) }) });
    expect(screen.getByTestId('status-strip').textContent).toContain(ko.endedReason_TeacherEnded);
    expect(screen.queryByTestId('remaining')).toBeNull();
  });
  it('shows an open class that has no step yet', async () => {
    await mountConsole({ view: view({ class: classInfo({ status: 'Open', phase: null }) }) });
    expect(text('phase-line')).toBe(ko.noPhase);
  });
  it('shows each child with whether they are here and eligible, who has the floor, and the state of Lumi', async () => {
    await mountConsole({
      view: view({
        rooms: [
          room('main', {
            floor: { holder: 'Child', nickname: 'Ji-woo', since_s: 3 },
            lumi: 'listening',
            members: [member('c1', 'Ji-woo'), member('c2', 'Min-seo', { present: false }), member('c3', 'Ha-eun', { eligible: false }), member('c4', 'Do-yun', { released: true })],
          }),
        ],
      }),
    });
    const rows = (id: string) => screen.getByTestId(`child-${id}`);
    expect(within(rows('c1')).getByTestId('here').textContent).toBe(ko.yes);
    expect(within(rows('c1')).getByText(ko.hasFloor)).toBeTruthy();
    expect(within(rows('c2')).getByTestId('here').textContent).toBe(ko.no);
    expect(within(rows('c2')).getByTestId('status').textContent).toBe(ko.status_away);
    expect(within(rows('c3')).getByTestId('eligible').textContent).toBe(ko.no);
    expect(within(rows('c3')).getByTestId('status').textContent).toBe(ko.status_notEligible);
    expect(within(rows('c4')).getByTestId('status').textContent).toBe(ko.status_released);
    expect(text('floor-main')).toContain(format(ko.floor_Child, { name: 'Ji-woo' }));
    expect(text('lumi-main')).toContain(ko.lumi_listening);
    expect(screen.getByTestId('floor-main').getAttribute('data-holder')).toBe('Child');
  });
  it('says what each room is doing: mode, ladder and drift', async () => {
    await mountConsole({ view: view({ rooms: [room('main', { mode: 'HandedBack', lumi: 'handed_back', ladder: { rung: 2, rungs: 4 }, drift: ['Silence', 'Overrun'] })] }) });
    expect(text('mode-main')).toBe(ko.mode_HandedBack);
    expect(text('ladder-main')).toBe(format(ko.ladderLine, { rung: 2, rungs: 4 }));
    expect(text('drift-main')).toContain(ko.drift_Silence);
    expect(text('drift-main')).toContain(ko.drift_Overrun);
    expect(text('lumi-main')).toContain(ko.lumi_handed_back);
  });
  it('shows a breakout beside the main room, by name', async () => {
    await mountConsole({ view: view({ rooms: [room('main'), room('b1', { members: [member('c9', 'Seo-jun')] })] }) });
    expect(within(screen.getByTestId('room-b1')).getByRole('heading').textContent).toBe(format(ko.roomBreakout, { id: 'b1' }));
    expect(within(screen.getByTestId('room-main')).getByRole('heading').textContent).toBe(ko.roomMain);
    expect(within(screen.getByTestId('child-c9')).getAllByText(format(ko.roomBreakout, { id: 'b1' })).length).toBeGreaterThan(0);
  });
  it('shows what a view holds and no more: a field the contract does not have never reaches the screen', async () => {
    const wired = wire(view()) as any;
    wired.rooms[0].members[0].transcript = 'Qxc-canary-words';
    wired.rooms[0].members[0].guardian_email = 'g@synthetic.example';
    const m = await mountConsole({ view: null });
    await say(m.api, wired);
    expect(document.body.textContent).not.toContain('Qxc-canary-words');
    expect(document.body.textContent).not.toContain('synthetic.example');
  });
  it('shows alert times in Pacific time', async () => {
    await mountConsole({ view: view({ alerts: [alert('a', 'handed_back', { at: '2026-12-02T18:41:00Z' })] }) });
    expect(screen.getByTestId('alert-handed_back').textContent).toContain(format(ko.alertAt, { time: '오전 10:41:00', zone: ko.pacificSuffix }));
  });
});

describe('commands', () => {
  it('are sent with their own key, to the class, and the result is said', async () => {
    const m = await mountConsole();
    fireEvent.click(screen.getByTestId('cmd-pause'));
    await settle();
    expect(m.api.sent.map((s) => [s.classId, s.request.name])).toContainEqual(['class-1', 'pause']);
    expect(text('result')).toBe(ko.done_pause);
    expect(screen.getByTestId('polite-region').textContent).toBe(ko.done_pause);
  });
  it('are sent for the room or the child they are about', async () => {
    const m = await mountConsole({ view: view({ rooms: [room('main'), room('b1', { mode: 'TakenOver', members: [member('c8', 'Dal-bit')] })] }) });
    fireEvent.click(screen.getByTestId('takeover-main'));
    fireEvent.click(screen.getByTestId('release-b1'));
    fireEvent.click(screen.getByTestId('invite-c1'));
    await settle();
    const sent = m.api.sent.map((s) => s.request);
    expect(sent).toContainEqual({ name: 'takeover', room: 'main' });
    expect(sent).toContainEqual({ name: 'release', room: 'b1' });
    expect(sent).toContainEqual({ name: 'invite', room: 'main', child: 'c1' });
  });
  it('are not offered when the view shows them to be refused, and say why', async () => {
    const m = await mountConsole({ view: view({ rooms: [room('main', { members: [member('c1', 'Ji-woo'), member('c3', 'Ha-eun', { eligible: false })] })] }) });
    expect(disabled('invite-c3')).toBe(true);
    expect(screen.getByTestId('invite-c3').getAttribute('title')).toBe(ko.why_child_not_invitable);
    expect(screen.getByTestId('invite-c3').getAttribute('aria-describedby')).not.toBeNull();
    expect(disabled('cmd-resume')).toBe(true);
    expect(disabled('cmd-start')).toBe(true);
    expect(text('commands')).toContain(ko.why_not_open);
    fireEvent.click(screen.getByTestId('invite-c3'));
    fireEvent.click(screen.getByTestId('cmd-resume'));
    await settle();
    expect(m.api.sent.filter((s) => s.request.name !== 'ack')).toEqual([]);
  });
  it('keep a refused button in the keyboard order: it is aria-disabled, never disabled', async () => {
    await mountConsole();
    const button = screen.getByTestId('cmd-resume') as HTMLButtonElement;
    expect(button.disabled).toBe(false);
    expect(button.getAttribute('aria-disabled')).toBe('true');
  });
  it('are not sent twice by a second press while the first is on its way', async () => {
    const api = new FakeApi();
    let release: () => void = () => undefined;
    api.command = (classId, request, key) => {
      api.sent.push({ classId, request, key });
      return new Promise<void>((resolve) => (release = resolve));
    };
    await mountConsole({ api });
    const pause = screen.getByTestId('cmd-pause');
    fireEvent.click(pause);
    fireEvent.click(pause);
    await settle();
    expect(api.sent.filter((s) => s.request.name === 'pause')).toHaveLength(1);
    expect(pause.getAttribute('aria-disabled')).toBe('true');
    release();
    await settle();
    expect(pause.getAttribute('aria-disabled')).toBeNull();
  });
  it('say in words why the server refused', async () => {
    const api = new FakeApi();
    api.fail.set('invite', new ApiError(409, 'not-invitable'));
    await mountConsole({ api });
    fireEvent.click(screen.getByTestId('invite-c1'));
    await settle();
    expect(text('result')).toBe(ko.error_not_invitable);
    expect(screen.getByTestId('result').className).toContain('bad');
  });
  it('say when the server cannot be reached', async () => {
    const api = new FakeApi();
    api.fail.set('skip', new ApiError(0, 'network'));
    await mountConsole({ api });
    fireEvent.click(screen.getByTestId('cmd-skip'));
    await settle();
    expect(text('result')).toBe(ko.error_network);
  });
  it('are given in English too, with the names in the labels', async () => {
    await mountConsole({ locale: 'en' });
    expect(screen.getByTestId('invite-c1').getAttribute('aria-label')).toBe(format(en.label_invite, { name: 'Ji-woo' }));
    expect(screen.getByTestId('takeover-main').getAttribute('aria-label')).toBe(format(en.label_takeover, { room: en.roomMain }));
  });
});

describe('the commands that ask first', () => {
  it('ends the class only after a second answer, and a cancel sends nothing', async () => {
    const m = await mountConsole();
    fireEvent.click(screen.getByTestId('cmd-end'));
    expect(m.api.sent.filter((s) => s.request.name === 'end')).toHaveLength(0);
    expect(document.activeElement).toBe(screen.getByTestId('end-cancel'));
    fireEvent.click(screen.getByTestId('end-cancel'));
    expect(screen.queryByTestId('end-confirm')).toBeNull();
    fireEvent.click(screen.getByTestId('cmd-end'));
    fireEvent.click(screen.getByTestId('end-yes'));
    await settle();
    expect(m.api.sent.filter((s) => s.request.name === 'end')).toHaveLength(1);
    expect(screen.queryByTestId('end-confirm')).toBeNull();
  });
  it('takes a child out only after a second answer, naming them', async () => {
    const m = await mountConsole();
    fireEvent.click(screen.getByTestId('remove-c2'));
    expect(text('remove-confirm')).toContain(format(ko.removeConfirmTitle, { name: 'Min-seo' }));
    expect(document.activeElement).toBe(screen.getByTestId('remove-cancel'));
    expect(m.api.sent.filter((s) => s.request.name === 'remove')).toHaveLength(0);
    fireEvent.click(screen.getByTestId('remove-yes'));
    await settle();
    expect(m.api.sent.filter((s) => s.request.name === 'remove').map((s) => s.request.child)).toEqual(['c2']);
  });
});

describe('a breakout', () => {
  it('is opened with the children chosen, and not before one is', async () => {
    const m = await mountConsole();
    expect(disabled('cmd-open-breakout')).toBe(true);
    const box = screen.getByLabelText('Min-seo');
    fireEvent.click(box);
    expect(disabled('cmd-open-breakout')).toBe(false);
    fireEvent.click(screen.getByTestId('cmd-open-breakout'));
    await settle();
    expect(m.api.sent.find((s) => s.request.name === 'openBreakout')?.request.body).toEqual({ members: ['c2'] });
    expect((screen.getByLabelText('Min-seo') as HTMLInputElement).checked).toBe(false);
  });
  it('sends only the children who are still there when it is opened', async () => {
    const m = await mountConsole();
    fireEvent.click(screen.getByLabelText('Min-seo'));
    fireEvent.click(screen.getByLabelText('Ji-woo'));
    await sayView(m.api, view({ rooms: [room('main', { members: [member('c1', 'Ji-woo'), member('c3', 'Ha-eun', { eligible: false })] })] }));
    fireEvent.click(screen.getByTestId('cmd-open-breakout'));
    await settle();
    expect(m.api.sent.find((s) => s.request.name === 'openBreakout')?.request.body).toEqual({ members: ['c1'] });
  });
  it('offers only the children who are ready, in the main room', async () => {
    await mountConsole();
    expect(screen.queryByLabelText('Ha-eun')).toBeNull();
    expect(screen.getByLabelText('Ji-woo')).toBeTruthy();
  });
  it('is acknowledged at once and every ten seconds: in the main room before one is open, in each breakout after', async () => {
    const m = await mountConsole();
    const acks = () => m.api.sent.filter((s) => s.request.name === 'ack').map((s) => s.request.room);
    expect(acks()).toEqual(['main']);
    await tick(m.clock, 9_999);
    expect(acks()).toEqual(['main']);
    await tick(m.clock, 1);
    expect(acks()).toEqual(['main', 'main']);
    await sayView(m.api, view({ rooms: [room('main'), room('b1'), room('b2')] }));
    await tick(m.clock, 10_000);
    expect(acks().slice(-2)).toEqual(['b1', 'b2']);
    expect(new Set(m.api.sent.map((s) => s.key)).size).toBe(m.api.sent.length); // each acknowledgement is its own act
  });
  it('warns when the acknowledgement does not reach the class, and stops warning when it does', async () => {
    const api = new FakeApi();
    api.fail.set('ack', new ApiError(0, 'network'));
    const m = await mountConsole({ api });
    expect(screen.getByTestId('ack-failing').textContent).toBe(ko.ackFailing);
    api.fail.delete('ack');
    await tick(m.clock, 10_000);
    expect(screen.queryByTestId('ack-failing')).toBeNull();
  });
});

describe('alerts', () => {
  it('have their live regions on the page before the first one, empty', async () => {
    await mountConsole({ view: null });
    expect(screen.getByTestId('assertive-region').textContent).toBe('');
    expect(screen.getByTestId('assertive-region').getAttribute('role')).toBe('alert');
    expect(screen.getByTestId('polite-region').getAttribute('aria-live')).toBe('polite');
  });
  it('say a safety hold at once and loudly, and show it large with what to do', async () => {
    const m = await mountConsole();
    const held = wire(view({ rooms: [room('main', { mode: 'SafetyHold', lumi: 'held' })] })) as { rooms: unknown };
    await say(m.api, { alerts: [alert('a-1', 'safety_hold', { room: 'main', nickname: 'Ji-woo' })], rooms: held.rooms });
    expect(screen.getByTestId('assertive-region').textContent).toBe(ko.announce_safety_hold);
    const card = screen.getByTestId('alert-safety_hold');
    expect(card.getAttribute('data-severity')).toBe('critical');
    expect(card.textContent).toContain(format(ko.alert_safety_hold, { room: ko.roomMain }));
    expect(card.textContent).toContain(ko.alertHint_safety_hold);
    expect(card.textContent).toContain(format(ko.alertAbout, { name: 'Ji-woo' }));
    expect(text('mode-main')).toBe(ko.mode_SafetyHold);
  });
  it('name an unknown speaker as one and blame no child', async () => {
    await mountConsole({ view: view({ alerts: [alert('a-1', 'safety_hold', { nickname: null })] }) });
    expect(text('alert-who')).toBe(ko.alertUnknownSpeaker);
  });
  it('say a lost breakout loudly, and a hand-back without raising the voice', async () => {
    const m = await mountConsole();
    await say(m.api, { alerts: [alert('a-2', 'handed_back', { room: 'b1' })] });
    expect(screen.getByTestId('assertive-region').textContent).toBe('');
    expect(screen.getByTestId('polite-region').textContent).toBe(ko.announce_handed_back);
    expect(screen.getByTestId('alert-handed_back').getAttribute('data-severity')).toBe('notice');
    await say(m.api, { alerts: [alert('a-2', 'handed_back', { room: 'b1' }), alert('a-3', 'breakout_ack_lost', { room: 'b1' })] });
    expect(screen.getByTestId('assertive-region').textContent).toBe(ko.announce_breakout_ack_lost);
  });
  it('are shown most urgent first and stay until acknowledged, and the acknowledgement is a command for that alert', async () => {
    const m = await mountConsole({ view: view({ rooms: [room('main'), room('b1', { members: [member('c9', 'Dal-bit')] })], alerts: [alert('a-1', 'handed_back'), alert('a-2', 'safety_hold', { room: 'b1' })] }) });
    const cards = screen.getByTestId('alerts').querySelectorAll('li.alert');
    expect([...cards].map((c) => c.getAttribute('data-alert-id'))).toEqual(['a-2', 'a-1']);
    fireEvent.click(screen.getByTestId('ack-a-2'));
    await settle();
    const ack = m.api.sent.find((s) => s.request.name === 'ackAlert');
    expect(ack?.request).toEqual({ name: 'ackAlert', room: 'b1', body: { alert_id: 'a-2' } });
    expect(screen.queryByTestId('ack-a-2')).toBeNull();
    expect(screen.getByTestId('ack-a-1')).toBeTruthy();
    expect(screen.getAllByTestId('answered-alert')).toHaveLength(1);
  });
  it('are acknowledged in the main room when the breakout they name has closed', async () => {
    const m = await mountConsole({ view: view({ alerts: [alert('a-1', 'breakout_ack_lost', { room: 'b7' })] }) });
    fireEvent.click(screen.getByTestId('ack-a-1'));
    await settle();
    expect(m.api.sent.find((s) => s.request.name === 'ackAlert')?.request).toEqual({ name: 'ackAlert', room: 'main', body: { alert_id: 'a-1' } });
  });
  it('are not cleared by an acknowledgement that the server refused', async () => {
    const api = new FakeApi();
    api.fail.set('ackAlert', new ApiError(0, 'network'));
    await mountConsole({ api, view: view({ alerts: [alert('a-1', 'safety_hold')] }) });
    fireEvent.click(screen.getByTestId('ack-a-1'));
    await settle();
    expect(screen.getByTestId('ack-a-1')).toBeTruthy();
    expect(text('result')).toBe(ko.error_network);
  });
  it('say that an acknowledgement changes nothing about a child, and say "none" when there is none', async () => {
    await mountConsole();
    expect(text('no-alerts')).toBe(ko.noAlerts);
    cleanup();
    await mountConsole({ view: view({ alerts: [alert('a-1', 'handed_back')] }) });
    expect(screen.getByTestId('alerts').textContent).toContain(ko.alertAckNote);
  });
  it('show an alert of a kind the console does not know as an alert', async () => {
    const m = await mountConsole({ view: null });
    const wired = wire(view({ alerts: [alert('a-1', 'other')] })) as any;
    wired.alerts[0].kind = 'something_new';
    await say(m.api, wired);
    expect(screen.getByTestId('alert-other')).toBeTruthy();
  });
  it('put the need into the title of the page', async () => {
    const m = await mountConsole({ view: view({ alerts: [alert('a-1', 'safety_hold')] }) });
    expect(m.page.title).toBe(`${format(ko.titleAlert, { title: format(ko.alert_safety_hold, { room: ko.roomMain }) })} · ${ko.consoleTitle}`);
    await sayView(m.api, view());
    expect(m.page.title).toBe(`${ko.consoleTitle} · ${ko.appName}`);
  });
});

describe('when Lumi is not in the room', () => {
  it('says so when the server says so, and keeps every command', async () => {
    const m = await mountConsole();
    await say(m.api, { facilitator: { alive: false, heartbeat_age_s: 40 } });
    expect(text('facilitator-lost')).toContain(ko.facilitatorLostTitle);
    expect(disabled('cmd-pause')).toBe(false);
    expect(disabled('takeover-main')).toBe(false);
    await say(m.api, { facilitator: { alive: true, heartbeat_age_s: 1 } });
    expect(screen.queryByTestId('facilitator-lost')).toBeNull();
  });
  it('says so when the heartbeat grows too old by itself, without a new message', async () => {
    const m = await mountConsole();
    expect(screen.queryByTestId('facilitator-lost')).toBeNull();
    await tick(m.clock, 12_000);
    expect(screen.queryByTestId('facilitator-lost')).toBeNull();
    await tick(m.clock, 2_000);
    expect(screen.getByTestId('facilitator-lost')).toBeTruthy();
  });
  it('is not said before a class starts', async () => {
    await mountConsole({ view: view({ class: classInfo({ status: 'Open', phase: null }), facilitator: { alive: false, heartbeat_age_s: 90 } }) });
    expect(screen.queryByTestId('facilitator-lost')).toBeNull();
  });
});

describe('the connection', () => {
  it('says when it is lost, keeps what it knew, and says when it is back', async () => {
    const m = await mountConsole();
    await act(async () => {
      m.api.endStream();
      await Promise.resolve();
    });
    await settle();
    expect(text('connection-lost')).toBe(format(ko.connLost, { n: 1 }));
    expect(screen.getByTestId('polite-region').textContent).toBe(ko.announce_stream_lost);
    expect(text('class-status')).toBe(ko.status_Running);
    await tick(m.clock, 1000);
    await sayView(m.api, view());
    expect(screen.queryByTestId('connection-lost')).toBeNull();
    expect(screen.getByTestId('polite-region').textContent).toBe(ko.announce_stream_back);
  });
  it('says so when a message cannot be read, and goes on showing the last good view', async () => {
    const m = await mountConsole();
    await say(m.api, { rooms: 'no' });
    expect(text('unreadable')).toBe(ko.connUnreadable);
    expect(text('class-status')).toBe(ko.status_Running);
    await sayView(m.api, view());
    expect(screen.queryByTestId('unreadable')).toBeNull();
  });
  it('closes the stream when the teacher leaves the class', async () => {
    const m = await mountConsole();
    m.unmount();
    expect(m.api.closed).toBe(1);
  });
});
