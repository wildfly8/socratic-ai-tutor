/** The typed confirmation of a deletion: the nickname, whatever the keyboard made of its letters, the case and the margins (the server compares the same way). */

const fold = (text: string): string => text.normalize('NFC').trim().toLowerCase();

export function typedMatches(typed: string, nickname: string): boolean {
  return fold(typed) !== '' && fold(typed) === fold(nickname);
}
