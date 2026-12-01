import test from 'node:test';
import assert from 'node:assert/strict';
import {amazonPoster, checkedPoster, descriptionPoster, effectivePoster, posterKey, selectPoster, withoutPoster} from '../src/posters.ts';

const original='https://img9.doubanio.com/view/photo/m/public/p111.jpg';
const chosen='https://img3.doubanio.com/view/photo/l/public/p222.jpg';
test('poster selection preserves edited text and inline images exactly',()=>{
  const body='\n\n◎简介\n\n我的编辑\n[img]https://image.tmdb.org/t/p/original/still.jpg[/img]';
  assert.equal(selectPoster(`[img]${original}[/img]${body}`,chosen),`[img]${chosen}[/img]${body}`);
  assert.equal(selectPoster('手工简介',chosen),`[img]${chosen}[/img]\n\n手工简介`);
  assert.equal(descriptionPoster(selectPoster('手工简介',chosen)),chosen);
  assert.equal(descriptionPoster(`[center][img]${original}[/img][/center]`),original);
  assert.equal(descriptionPoster(`[center][img]${original}[/img]Centered text[/center]`),'');
  assert.equal(posterKey(original),posterKey(original.replace('img9','img3').replace('/m/','/l/')));
});

test('release posters validate hosted covers and deduplicate resized versions',()=>{
  const cover='https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg';
  assert.equal(amazonPoster(cover),cover);
  assert.equal(amazonPoster(original),'');
  assert.equal(amazonPoster('https://m.media-amazon.com.evil/poster.jpg'),'');
  assert.equal(posterKey(cover),posterKey(cover.replace('._V1_','._V1_SX300_')));
  for (const value of [cover, original, 'https://image.tmdb.org/t/p/original/cover.jpg']) assert.equal(checkedPoster(value), value);
  for (const value of ['https://img9.doubanio.com.evil/cover.jpg', 'http://img9.doubanio.com/cover.jpg', 'https://img9.doubanio.com:8443/cover.jpg', 'https://user:pass@img9.doubanio.com/cover.jpg', 'https://img9.doubanio.com/cover.jpg#fragment']) assert.equal(checkedPoster(value), '');
});

test('PT-Gen description removes only a legacy leading cover',()=>{
  const prose='◎简介\n\nEdited text\n[img]https://image.tmdb.org/t/p/original/still.jpg[/img]';
  assert.equal(withoutPoster(` [center][img]${original}[/img][/center]\n\n${prose}`),prose);
  assert.equal(withoutPoster(prose),prose);
  assert.equal(withoutPoster(''), '');
});

test('effective cover uses only an explicit selection or the IMDb default',()=>{
  const imdbDefault='https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg';
  const alternateImdb='https://m.media-amazon.com/images/M/MV5B222@._V1_.jpg';
  assert.equal(effectivePoster('',imdbDefault),imdbDefault);
  assert.equal(effectivePoster(chosen,imdbDefault),chosen,'An explicit Douban choice overrides IMDb');
  assert.equal(effectivePoster(alternateImdb,imdbDefault),alternateImdb);
  assert.equal(effectivePoster('https://example.com/untrusted.jpg',imdbDefault),imdbDefault);
  assert.equal(effectivePoster('',original),'','Douban is never an automatic default');
  assert.equal(effectivePoster('','https://image.tmdb.org/t/p/original/cover.jpg'),'','TMDB is never an automatic default');
  assert.equal(effectivePoster('',''),'');
});
