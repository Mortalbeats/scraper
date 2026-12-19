const fs = require('fs');
const { JSDOM } = require('jsdom');

const html = fs.readFileSync('/home/user/scraper/tests/../app/src/main/assets/index.html', 'utf8');
const dom = new JSDOM(html, { runScripts: 'dangerously', url: 'https://readcomicsonline.ru/' });
const w = dom.window;

let pass = 0, fail = 0;
function ok(name, cond, extra) {
  if (cond) { pass++; console.log('  ✓', name); }
  else { fail++; console.log('  ✗', name, extra !== undefined ? JSON.stringify(extra) : ''); }
}

// ---------- fixture: category listing (mirrors readcomicsonline.ru structure) ----------
const catHtml = `<html><body>
<h1>Comic Directory</h1>
<div class="page-item-detail">
  <a href="https://readcomicsonline.ru/comic/1776-2025"><img
     src="https://cdn.readcomicsonline.ru/uploads/manga/1776-2025/cover/cover_250x350.jpg?v=1762910914"
     alt="1776 (2025-)"></a>
  <a href="https://readcomicsonline.ru/comic/1776-2025">1776 (2025-)</a>
  <div class="views">27,951</div>
  <a href="https://readcomicsonline.ru/comic-list/category/marvel-comics">Marvel Comics</a>
  <a href="https://readcomicsonline.ru/comic/1776-2025/5">#5</a>
</div>
<div class="page-item-detail">
  <a href="/comic/absolute-carnage-2019"><img
     src="https://cdn.readcomicsonline.ru/uploads/manga/absolute-carnage-2019/cover/cover_250x350.jpg?v=1757155520"
     alt="Absolute Carnage (2019)"></a>
  <a href="/comic/absolute-carnage-2019">Absolute Carnage (2019)</a>
  <div class="views">598,429</div>
  <a href="/comic-list/category/marvel-comics">Marvel Comics</a>
  <a href="/comic/absolute-carnage-2019/5">#5</a>
</div>
<div class="pagination"><a href="/comic-list/category/marvel-comics?page=2">Next →</a></div>
</body></html>`;

// ---------- fixture: comic detail ----------
const comicHtml = `<html><head><title>Detective Comics (2016-) — Read Comics Online</title></head><body>
<img src="https://cdn.readcomicsonline.ru/uploads/manga/detective-comics-2016/cover/cover_250x350.jpg?v=1757155981"
     alt="Detective Comics (2016-)">
<a href="https://readcomicsonline.ru/comic/detective-comics-2016/27SpecialEdition">Read First</a>
<h1>Detective Comics (2016-)</h1>
<div>Detective Comics Vol. 3</div>
<div>OngoingDC Comics👁 1,545,081Hot</div>
<div>Author: <a href="https://readcomicsonline.ru/comic-list/author/James%20Tynion%20IV">James Tynion IV</a></div>
<div>Genres: <a href="https://readcomicsonline.ru/comic-list/category/dc-comics">DC Comics</a></div>
<h3>Synopsis</h3>
<p>An unknown predator begins outdoing Batman, taking down dangerous threats with military precision.</p>
<h2>Chapters</h2>
<a href="https://readcomicsonline.ru/comic/detective-comics-2016/annual-2026">Detective Comics (2016-) #Annual 202631 Jul 2026</a>
<a href="https://readcomicsonline.ru/comic/detective-comics-2016/Annual%202">Detective Comics (2016-) #Annual 229 May 2019</a>
<a href="https://readcomicsonline.ru/comic/detective-comics-2016/1116">Detective Comics (2016-) #111616 Dec 2026</a>
<a href="https://readcomicsonline.ru/comic/detective-comics-2016/1115">Detective Comics (2016-) #111518 Nov 2026</a>
</body></html>`;

// ---------- fixture: reader page ----------
const readerHtml = `<html><head><title>Detective Comics (2016-) #1116 — Read Comics Online</title></head><body>
<div><a href="/comic/detective-comics-2016">Detective Comics (2016-) #1116</a></div>
<div><a href="/comic/detective-comics-2016/1115/26">‹ Prev</a> Page 1 / 26
     <a href="/comic/detective-comics-2016/1116/2">Next ›</a></div>
<div class="reader">
  <img src="https://cdn.readcomicsonline.ru/uploads/manga/detective-comics-2016/chapters/1116/02-803c8d024314d8064fd7c3238caf4140.webp" alt="page 2">
  <img src="https://cdn.readcomicsonline.ru/uploads/manga/detective-comics-2016/chapters/1116/01-c561b429593de725dde4aeaa28502b34.webp" alt="page 1">
  <img src="https://cdn.readcomicsonline.ru/uploads/manga/detective-comics-2016/chapters/1116/10-8c0ded4576b231d20e680bcf1c6b6f27.webp" alt="page 10">
  <img data-src="https://cdn.readcomicsonline.ru/uploads/manga/detective-comics-2016/chapters/1116/01-c561b429593de725dde4aeaa28502b34.webp" alt="dup">
  <img src="https://cdn.readcomicsonline.ru/uploads/manga/detective-comics-2016/cover/cover_250x350.jpg" alt="cover">
</div>
<div><a href="/comic/detective-comics-2016/1115">‹ Prev Chapter</a></div>
<div><a href="/comic/detective-comics-2016/Annual1">Next Chapter ›</a></div>
</body></html>`;

const DP = () => new w.DOMParser();

console.log('parseCards (category fixture):');
{
  const doc = DP().parseFromString(catHtml, 'text/html');
  const cards = w.parseCards(doc);
  ok('2 cards found', cards.length === 2, cards.map(c => c.slug));
  const [a, b] = cards;
  ok('card1 slug', a.slug === '1776-2025', a.slug);
  ok('card1 title', a.title === '1776 (2025-)', a.title);
  ok('card1 cover', /1776-2025\/cover\//.test(a.cover), a.cover);
  ok('card1 issue', a.issue === '#5', a.issue);
  ok('card1 publisher', a.publisher === 'Marvel Comics', a.publisher);
  ok('card1 views', a.views === '27,951', a.views);
  ok('card2 slug', b.slug === 'absolute-carnage-2019', b.slug);
  ok('card2 cover', /absolute-carnage-2019\/cover\//.test(b.cover), b.cover);
}

console.log('parseComic (detail fixture):');
{
  const doc = DP().parseFromString(comicHtml, 'text/html');
  const c = w.parseComic(doc, 'detective-comics-2016');
  ok('title', c.title === 'Detective Comics (2016-)', c.title);
  ok('cover', /detective-comics-2016\/cover\//.test(c.cover), c.cover);
  ok('status', c.status === 'Ongoing', c.status);
  ok('author', c.author === 'James Tynion IV', c.author);
  ok('genre DC', c.genres.length === 1 && c.genres[0].name === 'DC Comics', c.genres);
  ok('synopsis', /unknown predator/.test(c.synopsis), c.synopsis);
  ok('5 chapters (incl Read First target)', c.chapters.length === 5, c.chapters.map(x => x.id));
  const names = c.chapters.map(x => x.name);
  ok('chapter name fallback for Read First', names[0] === '#27 Special Edition', names[0]);
  ok('chapter name #Annual 2026', names[1] === '#Annual 2026', names[1]);
  ok('chapter name #Annual 2', names[2] === '#Annual 2', names[2]);
  ok('chapter name #1116', names[3] === '#1116', names[3]);
  ok('chapter name #1115', names[4] === '#1115', names[4]);
  ok('chapter dates', c.chapters[3].date === '16 Dec 2026', c.chapters[3].date);
  ok('chapter ids decoded', c.chapters[2].id === 'Annual 2', c.chapters[2].id);
}

console.log('parseChapter (reader fixture):');
{
  const doc = DP().parseFromString(readerHtml, 'text/html');
  const c = w.parseChapter(doc, 'detective-comics-2016', '1116');
  ok('3 unique pages', c.pages.length === 3, c.pages.length);
  ok('sorted by page number', /01-/.test(c.pages[0]) && /02-/.test(c.pages[1]) && /10-/.test(c.pages[2]),
     c.pages.map(p => p.split('/').pop()));
  ok('total 26', c.total === 26, c.total);
  ok('prev chapter', c.prevChapter === '1115', c.prevChapter);
  ok('next chapter', c.nextChapter === 'Annual1', c.nextChapter);
  ok('chapter title', /#1116/.test(c.chapterTitle), c.chapterTitle);
}

console.log('prettyChapter:');
{
  ok('#1116', w.prettyChapter('1116') === '#1116', w.prettyChapter('1116'));
  ok('Annual 2026', w.prettyChapter('annual-2026') === '#annual 2026', w.prettyChapter('annual-2026'));
}

console.log('splitHome:');
{
  const homeHtml = `<html><body>
    <div class="hot"><h2>🔥 Hot Comics</h2>
      <a href="/comic/hot-one"><img src="https://cdn.readcomicsonline.ru/uploads/manga/hot-one/cover/cover_250x350.jpg" alt="Hot One"></a>
      <a href="/comic/hot-two"><img src="https://cdn.readcomicsonline.ru/uploads/manga/hot-two/cover/cover_250x350.jpg" alt="Hot Two"></a>
    </div>
    <h2>Latest Releases</h2>
    <a href="/comic/late-one"><img src="https://cdn.readcomicsonline.ru/uploads/manga/late-one/cover/cover_250x350.jpg" alt="Late One"></a>
    <a href="/comic/late-two"><img src="https://cdn.readcomicsonline.ru/uploads/manga/late-two/cover/cover_250x350.jpg" alt="Late Two"></a>
  </body></html>`;
  const doc = DP().parseFromString(homeHtml, 'text/html');
  const cards = w.parseCards(doc);
  const { hot, latest } = w.splitHome(doc, cards);
  ok('hot = 2', hot.length === 2, hot.map(c => c.slug));
  ok('latest = 2', latest.length === 2, latest.map(c => c.slug));
}

console.log(`\n${pass} passed, ${fail} failed`);
process.exit(fail ? 1 : 0);
