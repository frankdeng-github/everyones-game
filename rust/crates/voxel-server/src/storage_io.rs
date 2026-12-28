use std::path::PathBuf;
use std::sync::mpsc::{self, Receiver, Sender};
use std::sync::Arc;
use std::thread::{self, JoinHandle};

use voxel_data::{ChunkPayloadV2, DataFixer, GameDataRegistry, RegionStore, WorldMetaSave};
use voxel_world::{ChunkPos, DimChunkPos, DimensionId};

pub enum StorageCommand {
    LoadChunk {
        pos: DimChunkPos,
    },
    SaveChunk {
        pos: DimChunkPos,
        voxels: Vec<u16>,
    },
    SaveChunksBatch {
        dim: DimensionId,
        chunks: Vec<(ChunkPos, Vec<u16>)>,
    },
    SaveWorldMeta(Box<WorldMetaSave>),
    Shutdown,
}

pub enum StorageResult {
    Loaded {
        pos: DimChunkPos,
        voxels: Option<Vec<u16>>,
    },
    Saved {
        pos: DimChunkPos,
    },
    MetaSaved,
    Error {
        pos: Option<DimChunkPos>,
        message: String,
    },
}

pub struct StorageIo {
    cmd_tx: Sender<StorageCommand>,
    res_rx: Receiver<StorageResult>,
    handle: Option<JoinHandle<()>>,
}

impl StorageIo {
    pub fn new(save_dir: PathBuf, registry: Arc<GameDataRegistry>) -> Self {
        let (cmd_tx, cmd_rx) = mpsc::channel();
        let (res_tx, res_rx) = mpsc::channel();
        let handle = thread::Builder::new()
            .name("voxel-region-io".to_string())
            .spawn(move || storage_loop(save_dir, registry, cmd_rx, res_tx))
            .expect("failed to spawn voxel region io thread");

        Self {
            cmd_tx,
            res_rx,
            handle: Some(handle),
        }
    }

    pub fn request_load(&self, pos: DimChunkPos) {
        let _ = self.cmd_tx.send(StorageCommand::LoadChunk { pos });
    }

    pub fn request_save(&self, pos: DimChunkPos, voxels: Vec<u16>) {
        let _ = self.cmd_tx.send(StorageCommand::SaveChunk { pos, voxels });
    }

    pub fn request_save_batch(&self, dim: DimensionId, chunks: Vec<(ChunkPos, Vec<u16>)>) {
        if chunks.is_empty() {
            return;
        }
        let _ = self
            .cmd_tx
            .send(StorageCommand::SaveChunksBatch { dim, chunks });
    }

    pub fn request_save_meta(&self, meta: WorldMetaSave) {
        let _ = self
            .cmd_tx
            .send(StorageCommand::SaveWorldMeta(Box::new(meta)));
    }

    pub fn try_recv(&self) -> Option<StorageResult> {
        self.res_rx.try_recv().ok()
    }
}

impl Drop for StorageIo {
    fn drop(&mut self) {
        let _ = self.cmd_tx.send(StorageCommand::Shutdown);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

fn storage_loop(
    save_dir: PathBuf,
    registry: Arc<GameDataRegistry>,
    cmd_rx: Receiver<StorageCommand>,
    res_tx: Sender<StorageResult>,
) {
    let store = RegionStore::new(&save_dir);
    while let Ok(cmd) = cmd_rx.recv() {
        match cmd {
            StorageCommand::Shutdown => break,
            StorageCommand::LoadChunk { pos } => {
                match DataFixer::load_chunk_with_legacy_fallback(
                    &store,
                    pos.dim.resource_id(),
                    pos.pos.x,
                    pos.pos.y,
                    pos.pos.z,
                    &registry,
                ) {
                    Ok(Some(dec)) => {
                        let _ = res_tx.send(StorageResult::Loaded {
                            pos,
                            voxels: Some(dec.voxels),
                        });
                    }
                    Ok(None) => {
                        let _ = res_tx.send(StorageResult::Loaded { pos, voxels: None });
                    }
                    Err(e) => {
                        let _ = res_tx.send(StorageResult::Error {
                            pos: Some(pos),
                            message: e.to_string(),
                        });
                    }
                }
            }
            StorageCommand::SaveChunk { pos, voxels } => {
                match ChunkPayloadV2::encode_from_ids(&voxels, &registry, None, None).and_then(
                    |payload| {
                        store.write_chunk(
                            pos.dim.resource_id(),
                            pos.pos.x,
                            pos.pos.y,
                            pos.pos.z,
                            &payload,
                        )
                    },
                ) {
                    Ok(()) => {
                        let _ = res_tx.send(StorageResult::Saved { pos });
                    }
                    Err(e) => {
                        let _ = res_tx.send(StorageResult::Error {
                            pos: Some(pos),
                            message: e.to_string(),
                        });
                    }
                }
            }
            StorageCommand::SaveChunksBatch { dim, chunks } => {
                let mut encoded = Vec::with_capacity(chunks.len());
                let mut encode_err = None;
                for (cpos, voxels) in chunks {
                    match ChunkPayloadV2::encode_from_ids(&voxels, &registry, None, None) {
                        Ok(payload) => encoded.push((cpos.x, cpos.y, cpos.z, payload)),
                        Err(e) => {
                            encode_err = Some(e.to_string());
                            break;
                        }
                    }
                }
                if let Some(msg) = encode_err {
                    let _ = res_tx.send(StorageResult::Error {
                        pos: None,
                        message: msg,
                    });
                    continue;
                }
                if let Err(e) = store.write_chunks_batch(dim.resource_id(), &encoded) {
                    let _ = res_tx.send(StorageResult::Error {
                        pos: None,
                        message: e.to_string(),
                    });
                }
            }
            StorageCommand::SaveWorldMeta(meta) => {
                match WorldMetaSave::write_atomic(&save_dir, &meta) {
                    Ok(()) => {
                        let _ = res_tx.send(StorageResult::MetaSaved);
                    }
                    Err(e) => {
                        let _ = res_tx.send(StorageResult::Error {
                            pos: None,
                            message: e.to_string(),
                        });
                    }
                }
            }
        }
    }
}
