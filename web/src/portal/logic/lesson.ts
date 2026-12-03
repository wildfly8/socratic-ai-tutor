/** Whether a lesson can start, and why not: the order of the gate's own refusals (specs/004-family FAM-I2, FAM-I3). The server decides; this only says in advance. */

import type { Child } from '../api/types';
import type { MessageKey } from '../i18n/messages';

export type StartBlock = 'deleted' | 'consent_needed' | 'safety_notice_pending' | 'lesson_running' | 'daily_limit_reached';

export function startBlock(child: Child, minStartMinutes: number): StartBlock | null {
  if (child.consent.status === 'deleted') return 'deleted';
  if (child.consent.status !== 'granted') return 'consent_needed';
  if (child.safety.pending.length > 0) return 'safety_notice_pending';
  if (child.lesson.running) return 'lesson_running';
  if (child.limit.remaining_minutes < minStartMinutes) return 'daily_limit_reached';
  return null;
}

/** The words for each reason (the plain states of the server's own refusals; a deleted child's is the one for deletion). */
export const BLOCK_TEXT: Readonly<Record<StartBlock, MessageKey>> = {
  deleted: 'state_consent_deleted',
  consent_needed: 'state_consent_needed',
  safety_notice_pending: 'state_safety_notice_pending',
  lesson_running: 'state_lesson_running',
  daily_limit_reached: 'state_daily_limit_reached',
};
