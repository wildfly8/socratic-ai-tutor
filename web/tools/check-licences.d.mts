export const ALLOWED: readonly string[];
export function expressionAllowed(text: string, allowed?: readonly string[]): boolean;
export function licenceExpression(manifest: { license?: unknown; licenses?: unknown }): string | null;
export function installedPackages(nodeModules: string): Array<{ name: string; version: string; path: string; manifest: Record<string, unknown> }>;
export function checkClosure(
  root: string,
  allowed?: readonly string[],
): { packages: number; licences: Record<string, number>; problems: Array<{ name: string; version: string; licence: string; reason: string }> } | null;
