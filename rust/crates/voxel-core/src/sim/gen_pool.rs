use std::cmp::Ordering;
use std::collections::BinaryHeap;
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::{Arc, Condvar, Mutex};
use std::thread::{self, JoinHandle};

use crate::{compute_chunk_light_local, ChunkData, DimChunkPos, TerrainGenerator};
use voxel_schema::{GameDataRegistry, WorldPresetDef};

pub struct GenTask {
    pub pos: DimChunkPos,
    pub seed: u64,
    pub priority: u32,
}

struct PrioritizedGenTask {
    priority: u32,
    seq: u64,
    task: GenTask,
}

impl PartialEq for PrioritizedGenTask {
    fn eq(&self, other: &Self) -> bool {
        self.priority == other.priority && self.seq == other.seq
    }
}

impl Eq for PrioritizedGenTask {}

impl PartialOrd for PrioritizedGenTask {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl Ord for PrioritizedGenTask {
    fn cmp(&self, other: &Self) -> Ordering {
        other
            .priority
            .cmp(&self.priority)
            .then_with(|| other.seq.cmp(&self.seq))
    }
}

pub struct GenResult {
    pub pos: DimChunkPos,
    pub chunk: ChunkData,
}

struct SharedQueue {
    heap: BinaryHeap<PrioritizedGenTask>,
    next_seq: u64,
    shutdown: bool,
}

pub struct GenPool {
    queue: Arc<(Mutex<SharedQueue>, Condvar)>,
    result_rx: Receiver<GenResult>,
    handles: Vec<JoinHandle<()>>,
}

impl GenPool {
    pub fn new(registry: Arc<GameDataRegistry>, num_workers: usize) -> Self {
        Self::new_with_preset(registry, None, num_workers)
    }

    pub fn new_with_preset(
        registry: Arc<GameDataRegistry>,
        preset: Option<Arc<WorldPresetDef>>,
        num_workers: usize,
    ) -> Self {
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
            let preset_clone = preset.clone();
            let tx = result_tx.clone();
            let handle = thread::Builder::new()
                .name(format!("voxel-gen-{i}"))
                .spawn(move || gen_loop(q, reg, preset_clone, tx))
                .expect("failed to spawn voxel gen thread");
            handles.push(handle);
        }

        Self {
            queue,
            result_rx,
            handles,
        }
    }

    pub fn submit(&self, task: GenTask) {
        let (lock, cvar) = &*self.queue;
        let mut guard = lock.lock().expect("gen queue mutex poisoned");
        let seq = guard.next_seq;
        guard.next_seq = guard.next_seq.wrapping_add(1);
        guard.heap.push(PrioritizedGenTask {
            priority: task.priority,
            seq,
            task,
        });
        cvar.notify_one();
    }

    pub fn try_recv(&self) -> Option<GenResult> {
        self.result_rx.try_recv().ok()
    }
}

impl Drop for GenPool {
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

fn gen_loop(
    queue: Arc<(Mutex<SharedQueue>, Condvar)>,
    registry: Arc<GameDataRegistry>,
    preset: Option<Arc<WorldPresetDef>>,
    tx: Sender<GenResult>,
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
            if guard.shutdown {
                return;
            }
            guard.heap.pop().map(|p| p.task)
        };

        let Some(task) = task else {
            continue;
        };

        let mut chunk = TerrainGenerator::generate_chunk_with_preset(
            task.seed,
            task.pos.pos,
            &registry,
            preset.as_deref(),
        );
        compute_chunk_light_local(&mut chunk, &registry);
        let _ = tx.send(GenResult {
            pos: task.pos,
            chunk,
        });
    }
}
