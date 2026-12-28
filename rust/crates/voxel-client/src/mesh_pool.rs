use std::cmp::Ordering;
use std::collections::BinaryHeap;
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::{self, JoinHandle};

use voxel_data::GameDataRegistry;
use voxel_world::{ChunkData, ChunkPos, DimChunkPos};

use crate::meshing::{build_chunk_mesh, ChunkMeshData, ChunkNeighborhood};

pub struct OwnedNeighbors {
    pub pos_x: Option<Arc<ChunkData>>,
    pub neg_x: Option<Arc<ChunkData>>,
    pub pos_y: Option<Arc<ChunkData>>,
    pub neg_y: Option<Arc<ChunkData>>,
    pub pos_z: Option<Arc<ChunkData>>,
    pub neg_z: Option<Arc<ChunkData>>,
}

pub struct MeshTask {
    pub pos: DimChunkPos,
    pub chunk: Arc<ChunkData>,
    pub neighbors: Box<OwnedNeighbors>,
    pub priority: u32,
}

struct PrioritizedMeshTask {
    priority: u32,
    seq: u64,
    task: MeshTask,
}

impl PartialEq for PrioritizedMeshTask {
    fn eq(&self, other: &Self) -> bool {
        self.priority == other.priority && self.seq == other.seq
    }
}

impl Eq for PrioritizedMeshTask {}

impl PartialOrd for PrioritizedMeshTask {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for PrioritizedMeshTask {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .priority
            .cmp(&self.priority)
            .then_with(|| other.seq.cmp(&self.seq))
    }
}

pub struct MeshResult {
    pub pos: DimChunkPos,
    pub mesh: ChunkMeshData,
}

struct SharedQueue {
    heap: BinaryHeap<PrioritizedMeshTask>,
    next_seq: u64,
    shutdown: bool,
}

pub struct MeshPool {
    queue: Arc<(Mutex<SharedQueue>, Condvar)>,
    result_rx: Receiver<MeshResult>,
    handles: Vec<JoinHandle<()>>,
}

impl MeshPool {
    pub fn new(registry: Arc<GameDataRegistry>, num_workers: usize) -> Self {
        let workers = num_workers.max(1);
        let queue = Arc::new((
            Mutex::new(SharedQueue {
                heap: BinaryHeap::new(),
                next_seq: 0,
                shutdown: false,
            }),
            Condvar::new(),
        ));
        let (result_tx, result_rx) = mpsc::channel();

        let mut handles = Vec::with_capacity(workers);
        for i in 0..workers {
            let q = Arc::clone(&queue);
            let reg = Arc::clone(&registry);
            let tx = result_tx.clone();
            let handle = thread::Builder::new()
                .name(format!("voxel-mesh-{i}"))
                .spawn(move || mesh_loop(q, reg, tx))
                .expect("failed to spawn voxel mesh thread");
            handles.push(handle);
        }

        Self {
            queue,
            result_rx,
            handles,
        }
    }

    pub fn submit(&self, task: MeshTask) {
        let (lock, cvar) = &*self.queue;
        let mut guard = lock.lock().expect("mesh queue mutex poisoned");
        let seq = guard.next_seq;
        guard.next_seq = guard.next_seq.wrapping_add(1);
        guard.heap.push(PrioritizedMeshTask {
            priority: task.priority,
            seq,
            task,
        });
        cvar.notify_one();
    }

    pub fn try_recv(&self) -> Option<MeshResult> {
        self.result_rx.try_recv().ok()
    }
}

impl Drop for MeshPool {
    fn drop(&mut self) {
        let (lock, cvar) = &*self.queue;
        if let Ok(mut guard) = lock.lock() {
            guard.shutdown = true;
            cvar.notify_all();
        }
        for handle in self.handles.drain(..) {
            let _ = handle.join();
        }
    }
}

fn mesh_loop(
    queue: Arc<(Mutex<SharedQueue>, Condvar)>,
    registry: Arc<GameDataRegistry>,
    tx: Sender<MeshResult>,
) {
    let (lock, cvar) = &*queue;
    loop {
        let task = {
            let mut guard = match lock.lock() {
                Ok(g) => g,
                Err(_) => return,
            };
            while guard.heap.is_empty() && !guard.shutdown {
                guard = match cvar.wait(guard) {
                    Ok(g) => g,
                    Err(_) => return,
                };
            }
            if guard.shutdown && guard.heap.is_empty() {
                return;
            }
            guard.heap.pop().map(|p| p.task)
        };

        let Some(task) = task else {
            continue;
        };

        let mut neighborhood = ChunkNeighborhood::new(&task.chunk);
        if let Some(c) = task.neighbors.pos_x.as_deref() {
            neighborhood.set_neighbor(1, 0, 0, c);
        }
        if let Some(c) = task.neighbors.neg_x.as_deref() {
            neighborhood.set_neighbor(-1, 0, 0, c);
        }
        if let Some(c) = task.neighbors.pos_y.as_deref() {
            neighborhood.set_neighbor(0, 1, 0, c);
        }
        if let Some(c) = task.neighbors.neg_y.as_deref() {
            neighborhood.set_neighbor(0, -1, 0, c);
        }
        if let Some(c) = task.neighbors.pos_z.as_deref() {
            neighborhood.set_neighbor(0, 0, 1, c);
        }
        if let Some(c) = task.neighbors.neg_z.as_deref() {
            neighborhood.set_neighbor(0, 0, -1, c);
        }

        let mesh = build_chunk_mesh(&task.chunk, &neighborhood, &registry);
        let _ = tx.send(MeshResult {
            pos: task.pos,
            mesh,
        });
    }
}

pub fn mesh_priority(player_chunk: ChunkPos, target: ChunkPos) -> u32 {
    let dx = (player_chunk.x - target.x).unsigned_abs();
    let dy = (player_chunk.y - target.y).unsigned_abs();
    let dz = (player_chunk.z - target.z).unsigned_abs();
    dx * dx + dy * dy + dz * dz
}
