use std::collections::HashMap;
use std::fs::{self, File};
use std::io::Write;
use std::path::Path;

use thiserror::Error;

const MAGIC: &[u8; 4] = b"EGMC";
const VERSION: u8 = 1;
pub const CHUNK_VOLUME: usize = 16 * 16 * 16;

#[derive(Debug, Error)]
pub enum StorageError {
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("Invalid chunk magic header")]
    InvalidMagic,
    #[error("Unsupported chunk version: {0}")]
    UnsupportedVersion(u8),
    #[error("Truncated chunk data")]
    Truncated,
    #[error("CRC32 mismatch: expected {expected:#010x}, got {actual:#010x}")]
    CrcMismatch { expected: u32, actual: u32 },
    #[error("Invalid palette index {0}")]
    InvalidPaletteIndex(u16),
    #[error("Decoded voxel count {0} does not match CHUNK_VOLUME")]
    InvalidVolume(usize),
    #[error("Unknown resource id: {0}")]
    UnknownResourceId(String),
    #[error("Unsupported save schema version: {0}")]
    UnsupportedSchemaVersion(u32),
    #[error("Invalid region header")]
    InvalidRegionHeader,
    #[error("Invalid region slot index: {0}")]
    InvalidSlotIndex(usize),
    #[error("World metadata JSON error: {0}")]
    MetaJson(String),
}

pub struct ChunkBinaryCodec;

impl ChunkBinaryCodec {
    pub fn encode(voxels: &[u16]) -> Result<Vec<u8>, StorageError> {
        if voxels.len() != CHUNK_VOLUME {
            return Err(StorageError::InvalidVolume(voxels.len()));
        }

        let mut palette: Vec<u16> = Vec::new();
        let mut palette_map: HashMap<u16, u16> = HashMap::new();
        for &v in voxels {
            palette_map.entry(v).or_insert_with(|| {
                let idx = palette.len() as u16;
                palette.push(v);
                idx
            });
        }

        let mut buf = Vec::with_capacity(256);
        buf.extend_from_slice(MAGIC);
        buf.push(VERSION);
        buf.extend_from_slice(&(palette.len() as u16).to_le_bytes());
        for &id in &palette {
            buf.extend_from_slice(&id.to_le_bytes());
        }

        let mut i = 0;
        while i < voxels.len() {
            let pidx = palette_map[&voxels[i]];
            let mut run: u16 = 1;
            while i + (run as usize) < voxels.len()
                && voxels[i + (run as usize)] == voxels[i]
                && run < u16::MAX
            {
                run += 1;
            }
            buf.extend_from_slice(&run.to_le_bytes());
            buf.extend_from_slice(&pidx.to_le_bytes());
            i += run as usize;
        }

        let crc = crc32fast::hash(&buf);
        buf.extend_from_slice(&crc.to_le_bytes());
        Ok(buf)
    }

    pub fn decode(bytes: &[u8]) -> Result<Vec<u16>, StorageError> {
        if bytes.len() < 4 + 1 + 2 + 4 {
            return Err(StorageError::Truncated);
        }
        if &bytes[0..4] != MAGIC {
            return Err(StorageError::InvalidMagic);
        }
        if bytes[4] != VERSION {
            return Err(StorageError::UnsupportedVersion(bytes[4]));
        }

        let (payload, crc_bytes) = bytes.split_at(bytes.len() - 4);
        let expected_crc = u32::from_le_bytes(crc_bytes.try_into().unwrap());
        let actual_crc = crc32fast::hash(payload);
        if expected_crc != actual_crc {
            return Err(StorageError::CrcMismatch {
                expected: expected_crc,
                actual: actual_crc,
            });
        }

        let mut pos = 5;
        let palette_len = u16::from_le_bytes([payload[pos], payload[pos + 1]]) as usize;
        pos += 2;
        if pos + palette_len * 2 > payload.len() {
            return Err(StorageError::Truncated);
        }
        let mut palette = Vec::with_capacity(palette_len);
        for _ in 0..palette_len {
            palette.push(u16::from_le_bytes([payload[pos], payload[pos + 1]]));
            pos += 2;
        }

        let mut out = Vec::with_capacity(CHUNK_VOLUME);
        while pos < payload.len() {
            if pos + 4 > payload.len() {
                return Err(StorageError::Truncated);
            }
            let run = u16::from_le_bytes([payload[pos], payload[pos + 1]]) as usize;
            let pidx = u16::from_le_bytes([payload[pos + 2], payload[pos + 3]]);
            pos += 4;
            let val = *palette
                .get(pidx as usize)
                .ok_or(StorageError::InvalidPaletteIndex(pidx))?;
            let new_len = out.len().saturating_add(run);
            if new_len > CHUNK_VOLUME {
                return Err(StorageError::InvalidVolume(new_len));
            }
            out.resize(new_len, val);
        }

        if out.len() != CHUNK_VOLUME {
            return Err(StorageError::InvalidVolume(out.len()));
        }
        Ok(out)
    }

    pub fn write_atomic(path: &Path, voxels: &[u16]) -> Result<(), StorageError> {
        let encoded = Self::encode(voxels)?;
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent)?;
        }
        let tmp_path = path.with_extension("egmc.tmp");
        {
            let mut f = File::create(&tmp_path)?;
            f.write_all(&encoded)?;
            f.sync_all()?;
        }
        fs::rename(&tmp_path, path)?;
        Ok(())
    }

    pub fn read_file(path: &Path) -> Result<Vec<u16>, StorageError> {
        let bytes = fs::read(path)?;
        Self::decode(&bytes)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roundtrip_egmc_codec() {
        let mut voxels = vec![0u16; CHUNK_VOLUME];
        for v in voxels.iter_mut().take(512) {
            *v = 3;
        }
        for v in voxels.iter_mut().take(600).skip(512) {
            *v = 1;
        }
        let encoded = ChunkBinaryCodec::encode(&voxels).expect("encode");
        let decoded = ChunkBinaryCodec::decode(&encoded).expect("decode");
        assert_eq!(voxels, decoded);
    }

    #[test]
    fn detects_crc_corruption() {
        let voxels = vec![2u16; CHUNK_VOLUME];
        let mut encoded = ChunkBinaryCodec::encode(&voxels).expect("encode");
        encoded[6] ^= 0xFF;
        let err = ChunkBinaryCodec::decode(&encoded).unwrap_err();
        assert!(matches!(err, StorageError::CrcMismatch { .. }));
    }

    #[test]
    fn rejects_rle_overflow_volume() {
        let mut payload = Vec::new();
        payload.extend_from_slice(MAGIC);
        payload.push(VERSION);
        payload.extend_from_slice(&1u16.to_le_bytes()); // palette_len = 1
        payload.extend_from_slice(&1u16.to_le_bytes()); // palette[0] = 1
                                                        // Two runs of 30000 -> 60000 > CHUNK_VOLUME (32768)
        payload.extend_from_slice(&30000u16.to_le_bytes());
        payload.extend_from_slice(&0u16.to_le_bytes());
        payload.extend_from_slice(&30000u16.to_le_bytes());
        payload.extend_from_slice(&0u16.to_le_bytes());
        let crc = crc32fast::hash(&payload);
        payload.extend_from_slice(&crc.to_le_bytes());

        let err = ChunkBinaryCodec::decode(&payload).unwrap_err();
        assert!(matches!(err, StorageError::InvalidVolume(30000)));
    }
}
