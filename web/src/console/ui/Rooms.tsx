import { format } from '../i18n/messages';
import type { Room } from '../api/types';
import { canRelease, canTakeOver } from '../logic/commands';
import { childStatus } from '../logic/view';
import { clock, secondsSince } from '../logic/time';
import { useClass } from './context';
import { CommandButton } from './shared';

function FloorLine({ room }: { room: Room }) {
  const { t, state, now } = useClass();
  const { holder, nickname, since_s: since } = room.floor;
  const words = holder === 'Child' ? (nickname === null ? t.floor_ChildUnknown : format(t.floor_Child, { name: nickname })) : t[`floor_${holder}`];
  const long = since + secondsSince(state.viewAt, now);
  return (
    <p className="room-floor" data-testid={`floor-${room.id}`} data-holder={holder}>
      <span className="label">{t.floorLabel}</span>
      <span className="value">{words}</span>
      {holder === 'Free' ? null : <span className="muted">{format(t.floorFor, { time: clock(long) })}</span>}
    </p>
  );
}

function RoomCard({ room }: { room: Room }) {
  const { t, view, roomName } = useClass();
  const name = roomName(room);
  return (
    <li className={`room mode-${room.mode}`} data-testid={`room-${room.id}`} data-mode={room.mode}>
      <div className="room-head">
        <h3 className="room-name">{name}</h3>
        <span className={`chip mode-${room.mode}`} data-testid={`mode-${room.id}`}>
          {t[`mode_${room.mode}`]}
        </span>
      </div>
      <FloorLine room={room} />
      <p className="room-lumi" data-testid={`lumi-${room.id}`} data-lumi={room.lumi}>
        <span className="label">{t.lumiTitle}</span>
        <span className={`value lumi-${room.lumi}`}>{t[`lumi_${room.lumi}`]}</span>
      </p>
      {room.ladder === null ? null : (
        <p className="room-ladder" data-testid={`ladder-${room.id}`}>
          {format(t.ladderLine, { rung: room.ladder.rung, rungs: room.ladder.rungs })}
        </p>
      )}
      <p className="room-drift" data-testid={`drift-${room.id}`}>
        <span className="label">{t.driftLabel}</span>
        {room.drift.length === 0 ? (
          <span className="value muted">{t.driftNone}</span>
        ) : (
          <span className="chips">
            {room.drift.map((kind) => (
              <span className="chip warn" key={kind}>
                {t[`drift_${kind}`]}
              </span>
            ))}
          </span>
        )}
      </p>
      <div className="room-members">
        <p className="label">{t.membersLabel}</p>
        {room.members.length === 0 ? (
          <p className="muted">{t.noMembers}</p>
        ) : (
          <ul className="chips" data-testid={`members-${room.id}`}>
            {room.members.map((member) => (
              <li key={member.id} className={`chip member status-${childStatus(member)}`}>
                {member.nickname}
              </li>
            ))}
          </ul>
        )}
      </div>
      <div className="room-actions">
        <CommandButton
          label={t.cmd_takeover}
          name={format(t.label_takeover, { room: name })}
          availability={canTakeOver(view, room)}
          request={{ name: 'takeover', room: room.id }}
          testid={`takeover-${room.id}`}
        />
        <CommandButton
          label={t.cmd_release}
          name={format(t.label_release, { room: name })}
          availability={canRelease(view, room)}
          request={{ name: 'release', room: room.id }}
          testid={`release-${room.id}`}
        />
      </div>
    </li>
  );
}

export function RoomsPanel() {
  const { t, view } = useClass();
  return (
    <section className="panel" aria-labelledby="rooms-heading" data-testid="rooms">
      <h2 id="rooms-heading">{t.roomsTitle}</h2>
      <ul className="rooms">
        {view.rooms.map((room) => (
          <RoomCard key={room.id} room={room} />
        ))}
      </ul>
    </section>
  );
}
