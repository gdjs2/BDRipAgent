import test from 'node:test';
import assert from 'node:assert/strict';
import {filterLibrary, groupLibrary, needsInput} from '../src/library.ts';

const job=(id, extra={})=>({id,title:'The Movie',year:2026,source_path:'Movie.mkv',source_size:100,source_mtime_ns:'1',analysis_profile:'x265-live',state:'ENCODING',tasks:[],...extra});
test('library filters search identity and distinguish pending decisions from completed jobs',()=>{
  const a=job('a'), b=job('b',{state:'COMPLETE',analysis_profile:'x264-live'}), c=job('c',{state:'WAITING_FOR_ENCODE_SELECTION'});
  assert.deepEqual(filterLibrary([a,b,c],'movie 2026 x264','complete'),[b]);
  assert.deepEqual(filterLibrary([a,b,c],'','input'),[c]);
  assert.deepEqual(filterLibrary([a,b,c],'unrelated','all'),[]);
  assert.equal(needsInput(job('d',{tracks_editable:true,track_analysis_complete:true})),true);
});
test('library groups variants only by unchanged source identity and supports older API data',()=>{
  const a=job('a'), b=job('b'), c=job('c',{source_mtime_ns:'2'}), d=job('d',{source_size:undefined});
  assert.deepEqual(groupLibrary([a,b,c,d]),[[a,b],[c],[d]]);
});
