import { useEffect, useRef, useState } from 'react';
import { format } from '../i18n/messages';
import { canInvite, canRemove } from '../logic/commands';
import { rosterRows, type RosterRow } from '../logic/view';
import { useClass } from './context';
import { CommandButton } from './shared';

function RemoveConfirm({ row, onDone }: { row: RosterRow; onDone: () => void }) {
  const { t, send } = useClass();
  const name = row.member.nickname;
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    cancel.current?.focus(); // the safe answer first
  }, []);
  return (
    <div className="confirm" role="group" aria-labelledby="remove-title" data-testid="remove-confirm">
      <h3 id="remove-title">{format(t.removeConfirmTitle, { name })}</h3>
      <p>{t.removeConfirmBody}</p>
      <div className="actions">
        <button type="button" className="btn" ref={cancel} onClick={onDone} data-testid="remove-cancel">
          {t.cancel}
        </button>
        <button
          type="button"
          className="btn danger"
          data-testid="remove-yes"
          onClick={() => {
            void send({ name: 'remove', child: row.member.id }).then(onDone);
          }}
        >
          {t.removeConfirmYes}
        </button>
      </div>
    </div>
  );
}

export function RosterPanel() {
  const { t, view, roomName } = useClass();
  const rows = rosterRows(view);
  const [removing, setRemoving] = useState<string | null>(null);
  const target = rows.find((row) => row.member.id === removing);
  return (
    <section className="panel" aria-labelledby="roster-heading" data-testid="roster">
      <h2 id="roster-heading">{t.rosterTitle}</h2>
      {rows.length === 0 ? (
        <p className="muted">{t.rosterEmpty}</p>
      ) : (
        <div className="table-wrap">
          <table className="roster">
            <thead>
              <tr>
                <th scope="col">{t.colName}</th>
                <th scope="col">{t.colRoom}</th>
                <th scope="col">{t.colHere}</th>
                <th scope="col">{t.colEligible}</th>
                <th scope="col">{t.colStatus}</th>
                <th scope="col">{t.colActions}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.member.id} data-testid={`child-${row.member.id}`} data-status={row.status}>
                  <th scope="row" className="name">
                    {row.member.nickname}
                    {row.hasFloor ? <span className="chip floor">{t.hasFloor}</span> : null}
                  </th>
                  <td>{roomName(row.room)}</td>
                  <td data-testid="here">{row.member.present ? t.yes : t.no}</td>
                  <td data-testid="eligible">{row.member.eligible ? t.yes : t.no}</td>
                  <td>
                    <span className={`chip status-${row.status}`} data-testid="status">
                      {t[`status_${row.status}`]}
                    </span>
                  </td>
                  <td className="row-actions">
                    <CommandButton
                      label={t.cmd_invite}
                      name={format(t.label_invite, { name: row.member.nickname })}
                      availability={canInvite(view, row.room, row.member)}
                      request={{ name: 'invite', room: row.room.id, child: row.member.id }}
                      testid={`invite-${row.member.id}`}
                      whyVisible={false}
                    />
                    <CommandButton
                      label={t.cmd_remove}
                      name={format(t.label_remove, { name: row.member.nickname })}
                      availability={canRemove(view)}
                      request={{ name: 'remove', child: row.member.id }}
                      tone="quiet"
                      testid={`remove-${row.member.id}`}
                      whyVisible={false}
                      onPress={() => setRemoving(row.member.id)}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">{t.eligibleNote}</p>
      {target === undefined ? null : <RemoveConfirm row={target} onDone={() => setRemoving(null)} />}
    </section>
  );
}
