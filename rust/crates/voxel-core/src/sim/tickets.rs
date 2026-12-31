use std::collections::{HashMap, HashSet};

use crate::{ChunkPos, DimChunkPos, DimensionId};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TicketKind {
    Player,
    CampBeacon,
    Forced,
}

#[derive(Debug, Clone)]
pub struct ChunkTicket {
    pub id: u64,
    pub kind: TicketKind,
    pub center: DimChunkPos,
    pub radius_xz: i32,
    pub radius_y: i32,
}

pub struct TicketDiff {
    pub to_load: Vec<DimChunkPos>,
    pub to_unload: Vec<DimChunkPos>,
}

pub struct ChunkTicketManager {
    tickets: HashMap<u64, ChunkTicket>,
    next_id: u64,
    grace_countdown: HashMap<DimChunkPos, u32>,
    unload_grace_ticks: u32,
}

impl ChunkTicketManager {
    pub fn new(unload_grace_ticks: u32) -> Self {
        Self {
            tickets: HashMap::new(),
            next_id: 1,
            grace_countdown: HashMap::new(),
            unload_grace_ticks,
        }
    }

    pub fn set_unload_grace_ticks(&mut self, ticks: u32) {
        self.unload_grace_ticks = ticks;
        for rem in self.grace_countdown.values_mut() {
            *rem = (*rem).min(ticks);
        }
    }

    pub fn add_ticket(
        &mut self,
        kind: TicketKind,
        center: DimChunkPos,
        radius_xz: i32,
        radius_y: i32,
    ) -> u64 {
        let id = self.next_id;
        self.next_id = self.next_id.wrapping_add(1);
        self.tickets.insert(
            id,
            ChunkTicket {
                id,
                kind,
                center,
                radius_xz,
                radius_y,
            },
        );
        id
    }

    pub fn update_ticket_center(&mut self, id: u64, center: DimChunkPos) {
        if let Some(t) = self.tickets.get_mut(&id) {
            t.center = center;
        }
    }

    pub fn remove_ticket(&mut self, id: u64) {
        self.tickets.remove(&id);
    }

    pub fn active_ticket_count(&self) -> usize {
        self.tickets.len()
    }

    pub fn required_chunks(&self) -> HashSet<DimChunkPos> {
        let mut req = HashSet::new();
        for t in self.tickets.values() {
            for dy in -t.radius_y..=t.radius_y {
                for dz in -t.radius_xz..=t.radius_xz {
                    for dx in -t.radius_xz..=t.radius_xz {
                        req.insert(DimChunkPos::new(
                            t.center.dim.clone(),
                            ChunkPos::new(
                                t.center.pos.x + dx,
                                t.center.pos.y + dy,
                                t.center.pos.z + dz,
                            ),
                        ));
                    }
                }
            }
        }
        req
    }

    pub fn reconcile(
        &mut self,
        loaded: &HashSet<DimChunkPos>,
        pending_gen: &HashSet<DimChunkPos>,
        active_dim: &DimensionId,
        player_chunk: ChunkPos,
    ) -> TicketDiff {
        let required = self.required_chunks();
        let mut to_load = Vec::new();
        for pos in &required {
            self.grace_countdown.remove(pos);
            if !loaded.contains(pos) && !pending_gen.contains(pos) {
                to_load.push(pos.clone());
            }
        }

        to_load.sort_by_key(|p| {
            let dim_pen = if &p.dim == active_dim {
                0u32
            } else {
                10_000u32
            };
            dim_pen + chunk_priority(player_chunk, p.pos)
        });

        let mut to_unload = Vec::new();
        for pos in loaded {
            if required.contains(pos) {
                continue;
            }
            let rem = self
                .grace_countdown
                .entry(pos.clone())
                .or_insert(self.unload_grace_ticks);
            if *rem == 0 {
                to_unload.push(pos.clone());
            } else {
                *rem -= 1;
            }
        }
        for pos in &to_unload {
            self.grace_countdown.remove(pos);
        }

        TicketDiff { to_load, to_unload }
    }
}

pub fn chunk_priority(player_chunk: ChunkPos, target: ChunkPos) -> u32 {
    let dx = (player_chunk.x - target.x).unsigned_abs();
    let dy = (player_chunk.y - target.y).unsigned_abs();
    let dz = (player_chunk.z - target.z).unsigned_abs();
    dx * dx + dy * dy + dz * dz
}
