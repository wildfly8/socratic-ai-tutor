import type { Catalog, MessageKey } from '../i18n/messages';
import { WINDOW_SETTINGS, type WindowSetting } from '../screen/controller';

const LABEL: Readonly<Record<WindowSetting, MessageKey>> = { quick: 'windowQuick', standard: 'windowStandard', patient: 'windowPatient' };

/**
 * How long the tutor waits through a pause (VOX-D23): quick, standard or patient. It is shown only when the account holds
 * the choice (VOX-Q18); the page keeps nothing, so the choice goes to whoever holds it (`WindowChoicePort`).
 */
export function WindowSelector({ current, onChoose, catalog }: { current: WindowSetting; onChoose: (setting: WindowSetting) => void; catalog: Catalog }) {
  return (
    <fieldset className="window" data-testid="window-selector">
      <legend>{catalog.windowLabel}</legend>
      {WINDOW_SETTINGS.map((setting) => (
        <label key={setting}>
          <input type="radio" name="silence-window" value={setting} checked={current === setting} onChange={() => onChoose(setting)} />
          <span>{catalog[LABEL[setting]]}</span>
        </label>
      ))}
    </fieldset>
  );
}
