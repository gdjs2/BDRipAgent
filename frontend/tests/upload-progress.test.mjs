import test from "node:test";
import assert from "node:assert/strict";
import {uploadProgress} from "../src/upload-progress.ts";

test("upload progress reports bytes, speed, percentage and remaining time",()=>{
  assert.deepEqual(uploadProgress(20_000_000,100_000_000,2000),{loaded:20_000_000,total:100_000_000,percent:20,bytesPerSecond:10_000_000,remainingSeconds:8});
});
test("zero-duration and completed transfers never display invalid speed or ETA",()=>{
  assert.equal(uploadProgress(0,100,0).bytesPerSecond,0);
  assert.equal(uploadProgress(0,100,0).remainingSeconds,null);
  assert.equal(uploadProgress(100,100,1000).percent,100);
  assert.equal(uploadProgress(100,100,1000).remainingSeconds,0);
  assert.equal(uploadProgress(-1,NaN,NaN).percent,0);
});
