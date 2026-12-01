import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { pathToFileURL } from 'node:url';
import { eventRooms, voiceWorker } from '../bot/event-voice.mjs';
test('opening window, confirmed bookings, cadre and approved leave', () => {
  const start = 10_000_000;
  const groups = [['training', {a:{start,messageId:'post',bookings:{a:'recruit',b:'cadre'}}}],
    ['sunday', {b:{start,postId:'post',type:'operation',seats:{one:{memberId:'c',status:'confirmed'},two:{memberId:'d',status:'awaiting_confirmation'}}}}]];
  const get = now => eventRooms(groups, now, (_,__,id) => id === 'a');
  assert.equal(get(start-600001).size,0);
  const rooms = get(start-600000);
  assert.deepEqual(rooms.get('training:a').members,['b']);
  assert.equal(rooms.get('training:a').cadre,true);
  assert.deepEqual(rooms.get('sunday:b').members,['c']);
  assert.equal(rooms.get('sunday:b').cadre,false);
  groups[1][1].b.type='training';
  assert.equal(get(start).get('sunday:b').cadre,true);
  assert.equal(get(start+14400000).size,0);
});
test('private creation, restart, withdrawal and cancellation', async () => {
  const dir = mkdtempSync(tmpdir()+'/tag-voice-');
  try {
    const cache = new Map();
    let created = 0;
    const channel = {id:'room',name:'Course',permissionOverwrites:{set: async rows => {
      channel.permissionOverwrites.cache = new Map(rows.map(r=>[r.id,{type:r.type,allow:{bitfield:r.allow??0n},deny:{bitfield:r.deny??0n}}]));
    }},delete:async()=>cache.delete('room')};
    const guild = {id:'guild',client:{user:{id:'bot'}},channels:{cache,create:async opts=>{
      created++;
      assert.ok(opts.permissionOverwrites.find(r=>r.id==='guild').deny);
      await channel.permissionOverwrites.set(opts.permissionOverwrites);
      cache.set('room',channel);
      return channel;
    }}};
    const rooms = new Map([['training:1',{name:'Course',cadre:true,members:['student']}]]);
    const worker = () => voiceWorker(guild,'cadre',()=>rooms,pathToFileURL(dir+'/ids.json'));
    await worker()();
    assert.ok(channel.permissionOverwrites.cache.has('student'));
    rooms.get('training:1').members=['replacement'];
    await worker()();
    assert.equal(created,1);
    assert.ok(channel.permissionOverwrites.cache.has('replacement'));
    assert.ok(!channel.permissionOverwrites.cache.has('student'));
    rooms.clear();
    await worker()();
    assert.equal(cache.size,0);
  } finally { rmSync(dir,{recursive:true}); }
});
