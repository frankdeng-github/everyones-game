use std::cmp::Ordering;
use std::collections::BinaryHeap;
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::{self, JoinHandle};

use voxel_core::{
    build_chunk_mesh, ChunkData, ChunkMeshData, ChunkNeighborhood, ChunkPos, TerrainGenerator,
};
use voxel_data::GameDataRegistry;

pub enum WorkerTask {
    GenChunk {
        pos: ChunkPos,
        seed: u64,
        priority: u32,
    },
    MeshChunk {
        pos: ChunkPos,
        chunk: Arc<ChunkData>,
        neighbors: Box<OwnedNeighbors>,
        priority: u32,
    },
}

pub struct OwnedNeighbors {
    pub pos_x: Option<Arc<ChunkData>>,
    pub neg_x: Option<Arc<ChunkData>>,
    pub pos_y: Option<Arc<ChunkData>>,
    pub neg_y: Option<Arc<ChunkData>>,
    pub pos_z: Option<Arc<ChunkData>>,
    pub neg_z: Option<Arc<ChunkData>>,
}

struct PrioritizedTask {
    priority: u32,
    seq: u64,
    task: WorkerTask,
}

impl PartialEq for PrioritizedTask {
    fn eq(&self, other: &Self) -> bool {
        self.priority == other.priority && self.seq == other.seq
    }
}

impl Eq for PrioritizedTask {}

impl PartialOrd for PrioritizedTask {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for PrioritizedTask {
    fn cmp(&self, other: &Self) -> Ordering {
        // Lower priority number = higher urgency (closer to player)
        other
            .priority
            .cmp(&self.priority)
            .then_with(|| other.seq.cmp(&self.seq))
    }
}

pub enum WorkerResult {
    ChunkGenerated { pos: ChunkPos, chunk: ChunkData },
    ChunkMeshed { pos: ChunkPos, mesh: ChunkMeshData },
}

struct SharedQueue {
    heap: BinaryHeap<PrioritizedTask>,
    next_seq: u64,
    shutdown: bool,
}

pub struct WorkerPool {
    queue: Arc<(Mutex<SharedQueue>, Condvar)>,
    result_rx: Receiver<WorkerResult>,
    handles: Vec<JoinHandle<()>>,
}

impl WorkerPool {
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
                .name(format!("voxel-worker-{i}"))
                .spawn(move || worker_loop(q, reg, tx))
                .expect("failed to spawn voxel worker thread");
            handles.push(handle);
        }

        Self {
            queue,
            result_rx,
            handles,
        }
    }

    pub fn submit(&self, task: WorkerTask) {
        let priority = match &task {
            WorkerTask::GenChunk { priority, .. } => *priority,
            WorkerTask::MeshChunk { priority, .. } => *priority,
        };
        let (lock, cvar) = &*self.queue;
        let mut guard = lock.lock().expect("worker queue mutex poisoned");
        let seq = guard.next_seq;
        guard.next_seq = guard.next_seq.wrapping_add(1);
        guard.heap.push(PrioritizedTask {
            priority,
            seq,
            task,
        });
        cvar.notify_one();
    }

    pub fn try_recv(&self) -> Option<WorkerResult> {
        self.result_rx.try_recv().ok()
    }
}

impl Drop for WorkerPool {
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

fn worker_loop(
    queue: Arc<(Mutex<SharedQueue>, Condvar)>,
    registry: Arc<GameDataRegistry>,
    tx: Sender<WorkerResult>,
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

        match task {
            WorkerTask::GenChunk { pos, seed, .. } => {
                let chunk = TerrainGenerator::generate_chunk(seed, pos, &registry);
                let _ = tx.send(WorkerResult::ChunkGenerated { pos, chunk });
            }
            WorkerTask::MeshChunk {
                pos,
                chunk,
                neighbors,
                ..
            } => {
                let mut neighborhood = ChunkNeighborhood::new(&chunk);
                if let Some(c) = neighbors.pos_x.as_deref() {
                    neighborhood.set_neighbor(1, 0, 0, c);
                }
                if let Some(c) = neighbors.neg_x.as_deref() {
                    neighborhood.set_neighbor(-1, 0, 0, c);
                }
                if let Some(c) = neighbors.pos_y.as_deref() {
                    neighborhood.set_neighbor(0, 1, 0, c);
                }
                if let Some(c) = neighbors.neg_y.as_deref() {
                    neighborhood.set_neighbor(0, -1, 0, c);
                }
                if let Some(c) = neighbors.pos_z.as_deref() {
                    neighborhood.set_neighbor(0, 0, 1, c);
                }
                if let Some(c) = neighbors.neg_z.as_deref() {
                    neighborhood.set_neighbor(0, 0, -1, c);
                }
                let mesh = build_chunk_mesh(&chunk, &neighborhood, &registry);
                let _ = tx.send(WorkerResult::ChunkMeshed { pos, mesh });
            }
        }
    }
}

pub fn chunk_priority(player_chunk: ChunkPos, target: ChunkPos) -> u32 {
    let dx = (player_chunk.x - target.x).unsigned_abs();
    let dy = (player_chunk.y - target.y).unsigned_abs();
    let dz = (player_chunk.z - target.z).unsigned_abs();
    dx * dx + dy * dy + dz * dz
}
