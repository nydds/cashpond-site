/**
 * Return 404 for repository files that sit in the site root but are not
 * public site content: publish/build/check/test scripts (*.py), backup
 * files (*.bak, *.bak_YYYYMMDD...), repo docs (*.md) and dotfiles.
 *
 * Cloudflare Pages serves the repository root as static assets, so without
 * this guard those files are publicly downloadable. They stay in the repo
 * at their usual paths (the publishing scripts read/write them there).
 *
 * Only the narrow routes listed in /_routes.json reach this Function, so
 * normal page traffic (/, /entry/*, /page/*, /assets/*, feeds) is still
 * served straight from static assets with zero Function invocations.
 * Anything else falls through to context.next() untouched.
 */

const BLOCKED_EXACT = ['/readme.md', '/.gitignore', '/.nojekyll'];

function isNonContentPath(pathname) {
  const p = pathname.toLowerCase();
  if (BLOCKED_EXACT.includes(p)) return true;
  if (p.endsWith('.py')) return true; // publish_entry.py, build_*.py, check_site.py, test_*.py
  if (p.endsWith('.md')) return true; // README.md and any future repo docs
  if (p.includes('.bak')) return true; // *.bak, *.bak_20261207_gsc, ...
  return false;
}

export async function onRequest(context) {
  const { pathname } = new URL(context.request.url);
  if (!isNonContentPath(pathname)) {
    return context.next();
  }
  return new Response('Not Found\n', {
    status: 404,
    headers: {
      'content-type': 'text/plain; charset=utf-8',
      'cache-control': 'no-store',
      'x-robots-tag': 'noindex',
    },
  });
}
