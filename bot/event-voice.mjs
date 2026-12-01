import { ChannelType, PermissionFlagsBits as P, OverwriteType } from 'discord.js';
import { readFileSync, renameSync, writeFileSync } from 'node:fs';

const access = P.ViewChannel | P.Connect | P.Speak;
export function eventRooms(groups, now, onLeave) {
  const rooms = new Map();
  for (const [kind, events] of groups) {
    for (const [id, event] of Object.entries(events)) {
      const training = kind === 'training';
      if (!(training ? event.messageId : event.postId) || event.archivedAt || event.cancelledAt ||
          !(now >= event.start - 600_000 && now < event.start + 4 * 3_600_000)) continue;
      const candidates = training ? Object.keys(event.bookings ?? {}) :
        Object.values(event.seats ?? {}).filter(s => s.status === 'confirmed').map(s => s.memberId);
      rooms.set(kind + ':' + id, {
        name: String(event.title || event.type || 'TAG event').slice(0, 100),
        cadre: training || event.type === 'training',
        members: [...new Set(candidates)].filter(member => member && !onLeave(kind, event, member)),
      });
    }
  }
  return rooms;
}

export function voiceWorker(guild, cadreId, getRooms, file = new URL('./event-voice-rooms.json', import.meta.url)) {
  let busy = false;
  let ids;
  const save = () => {
    const tmp = new URL(file.href + '.tmp');
    writeFileSync(tmp, JSON.stringify(ids), {mode: 0o600});
    renameSync(tmp, file);
  };
  return async () => {
    if (busy) return;
    busy = true;
    try {
      if (!ids) {
        try { ids = JSON.parse(readFileSync(file, 'utf8')); }
        catch (err) { if (err.code !== 'ENOENT') throw err; ids = {}; }
      }
      const rooms = getRooms();
      for (const key of new Set([...Object.keys(ids), ...rooms.keys()])) {
        try {
          const room = rooms.get(key);
          let channel = ids[key] && guild.channels.cache.get(ids[key]);
          if (!channel && ids[key]) {
            try { channel = await guild.channels.fetch(ids[key]); }
            catch (err) { if (err.code !== 10003) throw err; }
          }
          if (!room) {
            if (channel) await channel.delete('TAG event closed');
            delete ids[key];
            save();
            continue;
          }
          const overwrites = [
            {id: guild.id, type: OverwriteType.Role, deny: P.ViewChannel | P.Connect},
            {id: guild.client.user.id, type: OverwriteType.Member, allow: access | P.ManageChannels | P.ManageRoles},
            ...(room.cadre ? [{id: cadreId, type: OverwriteType.Role, allow: access}] : []),
            ...room.members.map(id => ({id, type: OverwriteType.Member, allow: access})),
          ];
          if (!channel) {
            channel = await guild.channels.create({name: room.name, type: ChannelType.GuildVoice, permissionOverwrites: overwrites});
            ids[key] = channel.id;
            save();
          } else {
            const current = channel.permissionOverwrites.cache;
            if (current.size !== overwrites.length || overwrites.some(o => {
              const old = current.get(o.id);
              return !old || old.type !== o.type || old.allow.bitfield !== (o.allow ?? 0n) || old.deny.bitfield !== (o.deny ?? 0n);
            })) await channel.permissionOverwrites.set(overwrites);
            if (channel.name !== room.name) await channel.setName(room.name);
          }
        } catch (err) { console.warn('TAG event voice room', key, err.message); }
      }
    } finally { busy = false; }
  };
}
