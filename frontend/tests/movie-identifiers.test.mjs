import test from 'node:test';
import assert from 'node:assert/strict';
import {movieIdentifiers, movieUrl} from '../src/movie-identifiers.ts';

test('movie IDs use explicit platform references and canonical links', () => {
  assert.deepEqual(movieIdentifiers('tt27811632', 'https://movie.douban.com/subject/26967871/', '◎TMDB链接 https://www.themoviedb.org/movie/123-silent-friend\n◎IMDb链接 https://www.imdb.com/title/tt27811632/'), {imdb_id:'tt27811632',tmdb_id:'123',douban_id:'26967871'});
  assert.equal(movieUrl('douban','26967871'),'https://movie.douban.com/subject/26967871/');
  assert.equal(movieUrl('tmdb','123'),'https://www.themoviedb.org/movie/123');
});

test('ambiguous IDs and lookalike domains never become movie links', () => {
  const text = 'https://imdb.com.evil/title/tt1234567/ https://user@movie.douban.com/subject/123/ https://movie.douban.com/subject/123/ https://movie.douban.com/subject/456/ https://www.themoviedb.org/tv/123';
  assert.deepEqual(movieIdentifiers(null,undefined,text),{imdb_id:null,tmdb_id:null,douban_id:null});
});

test('an unrelated link in edited text cannot override the job identity', () => {
  assert.deepEqual(movieIdentifiers('tt27811632',undefined,'Related movie: https://movie.douban.com/subject/999999/'),{imdb_id:'tt27811632',tmdb_id:null,douban_id:null});
});
