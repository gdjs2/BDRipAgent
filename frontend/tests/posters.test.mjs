import test from 'node:test';
import assert from 'node:assert/strict';
import {amazonPoster, descriptionPoster, posterKey, selectPoster} from '../src/posters.ts';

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

test('release posters use Amazon covers and deduplicate resized versions',()=>{
  const cover='https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg';
  assert.equal(amazonPoster(cover),cover);
  assert.equal(amazonPoster(original),'');
  assert.equal(amazonPoster('https://m.media-amazon.com.evil/poster.jpg'),'');
  assert.equal(posterKey(cover),posterKey(cover.replace('._V1_','._V1_SX300_')));
});
