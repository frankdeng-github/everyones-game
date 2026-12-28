use std::fs;
use std::path::{Path, PathBuf};
use std::sync::mpsc::{self, Receiver, Sender};
use std::thread::{self, JoinHandle};

use voxel_core::ChunkPos;
use voxel_data::ChunkBinaryCodec;

pub enum StorageCommand {
    Save { pos: ChunkPos, voxels: Vec<u16> },
    Load { pos: ChunkPos },
    Shutdown,
}

pub enum StorageResult {
    Saved {
        pos: ChunkPos,
    },
    Loaded {
        pos: ChunkPos,
        voxels: Option<Vec<u16>>,
    },
    Error {
        pos: ChunkPos,
        message: String,
    },
}

pub struct StorageIo {
    cmd_tx: Sender<StorageCommand>,
    res_rx: Receiver<StorageResult>,
    handle: Option<JoinHandle<()>>,
}

impl StorageIo {
    pub fn new(save_dir: PathBuf) -> Self {
        let (cmd_tx, cmd_rx) = mpsc::channel();
        let (res_tx, res_rx) = mpsc::channel();
        let handle = thread::Builder::new()
            .name("voxel-storage-io".to_string())
            .spawn(move || storage_loop(save_dir, cmd_rx, res_tx))
            .expect("failed to spawn voxel storage io thread");

        Self {
            cmd_tx,
            res_rx,
            handle: Some(handle),
        }
    }

    pub fn request_save(&self, pos: ChunkPos, voxels: Vec<u16>) {
        let _ = self.cmd_tx.send(StorageCommand::Save { pos, voxels });
    }

    pub fn request_load(&self, pos: ChunkPos) {
        let _ = self.cmd_tx.send(StorageCommand::Load { pos });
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

fn chunk_file_path(dir: &Path, pos: ChunkPos) -> PathBuf {
    dir.join(format!("chunk_{}_{}_{}.egmc", pos.x, pos.y, pos.z))
}

fn storage_loop(
    save_dir: PathBuf,
    cmd_rx: Receiver<StorageCommand>,
    res_tx: Sender<StorageResult>,
) {
    if let Err(e) = fs::create_dir_all(&save_dir) {
        let _ = res_tx.send(StorageResult::Error {
            pos: ChunkPos::new(0, 0, 0),
            message: format!("failed to create save dir: {e}"),
        });
    }

    while let Ok(cmd) = cmd_rx.recv() {
        match cmd {
            StorageCommand::Shutdown => break,
            StorageCommand::Save { pos, voxels } => {
                let path = chunk_file_path(&save_dir, pos);
                match ChunkBinaryCodec::write_atomic(&path, &voxels) {
                    Ok(()) => {
                        let _ = res_tx.send(StorageResult::Saved { pos });
                    }
                    Err(e) => {
                        let _ = res_tx.send(StorageResult::Error {
                            pos,
                            message: e.to_string(),
                        });
                    }
                }
            }
            StorageCommand::Load { pos } => {
                let path = chunk_file_path(&save_dir, pos);
                if !path.exists() {
                    let _ = res_tx.send(StorageResult::Loaded { pos, voxels: None });
                    continue;
                }
                match ChunkBinaryCodec::read_file(&path) {
                    Ok(voxels) => {
                        let _ = res_tx.send(StorageResult::Loaded {
                            pos,
                            voxels: Some(voxels),
                        });
                    }
                    Err(e) => {
                        let _ = res_tx.send(StorageResult::Error {
                            pos,
                            message: e.to_string(),
                        });
                    }
                }
            }
        }
    }
}
