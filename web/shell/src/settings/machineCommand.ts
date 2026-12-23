/** Puts the daemon on a machine, from a checkout of Prakta there. */
export const INSTALL_DAEMON = "uv tool install ./machine";

const quoted = (value: string): string =>
  /^[A-Za-z0-9_@%+=:,./-]+$/.test(value) ? value : `'${value.replaceAll("'", "'\"'\"'")}'`;

/** What joins a machine and keeps it connected. */
export const installCommand = (server: string, token: string): string =>
  `prakta-machine install --server ${quoted(server)} --token ${quoted(token)}`;

/** The address another machine can dial, or null when this one is no use to it. */
export function serverOrigin(typed: string): string | null {
  try {
    const url = new URL(typed.trim());
    if (!/^https?:$/.test(url.protocol) || !url.hostname || /^(localhost|127\.|\[?::1\]?$)/.test(url.hostname)) return null;
    return url.pathname === "/" && !url.search && !url.hash ? url.origin : null;
  } catch {
    return null;
  }
}
