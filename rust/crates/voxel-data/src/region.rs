use std::collections::HashMap;
use std::fs::{self, File};
use std::io::Write;
use std::path::{Path, PathBuf};

use crate::registry::GameDataRegistry;
use crate::resource_id::ResourceId;
use crate::storage::{StorageError, CHUNK_VOLUME};

pub const REGION_MAGIC: &[u8; 4] = b"EGRG";
pub const REGION_VERSION: u16 = 1;
pub const REGION_DIM_X: i32 = 8;
pub const REGION_DIM_Y: i32 = 4;
pub const REGION_DIM_Z: i32 = 8;
pub const REGION_SLOT_COUNT: usize = 256;
const REGION_HEADER_BYTES: usize = 4 + 2 + 2 + REGION_SLOT_COUNT * 12;

pub const CHUNK_V2_MAGIC: &[u8; 4] = b"EGC2";
pub const CHUNK_V2_VERSION: u8 = 2;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub struct RegionCoord {
    pub rx: i32,
    pub ry: i32,
    pub rz: i32,
}

impl RegionCoord {
    pub fn from_chunk(cx: i32, cy: i32, cz: i32) -> (Self, usize) {
        let rx = cx.div_euclid(REGION_DIM_X);
        let ry = cy.div_euclid(REGION_DIM_Y);
        let rz = cz.div_euclid(REGION_DIM_Z);
        let lx = cx.rem_euclid(REGION_DIM_X);
        let ly = cy.rem_euclid(REGION_DIM_Y);
        let lz = cz.rem_euclid(REGION_DIM_Z);
        let slot = ((ly * REGION_DIM_Z + lz) * REGION_DIM_X + lx) as usize;
        (Self { rx, ry, rz }, slot)
    }

    pub fn file_name(&self) -> String {
        format!("r.{}.{}.{}.egr", self.rx, self.ry, self.rz)
    }

    pub fn path_in_dimension(save_root: &Path, dim: &ResourceId, coord: Self) -> PathBuf {
        save_root
            .join("dimensions")
            .join(dim.namespace())
            .join(dim.path())
            .join("regions")
            .join(coord.file_name())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct DecodedChunkV2 {
    pub voxels: Vec<u16>,
    pub light: Option<Vec<u8>>,
    pub state_meta: Option<Vec<u8>>,
}

pub struct ChunkPayloadV2;

impl ChunkPayloadV2 {
    pub fn encode_from_ids(
        voxels: &[u16],
        registry: &GameDataRegistry,
        light: Option<&[u8]>,
        state_meta: Option<&[u8]>,
    ) -> Result<Vec<u8>, StorageError> {
        if voxels.len() != CHUNK_VOLUME {
            return Err(StorageError::InvalidVolume(voxels.len()));
        }

        let mut palette: Vec<String> = Vec::new();
        let mut palette_map: HashMap<u16, u16> = HashMap::new();
        for &id in voxels {
            if let std::collections::hash_map::Entry::Vacant(e) = palette_map.entry(id) {
                let rid = registry
                    .block_resource_id(id)
                    .ok_or_else(|| StorageError::UnknownResourceId(format!("id:{id}")))?;
                let idx = palette.len() as u16;
                palette.push(rid.as_str().to_string());
                e.insert(idx);
            }
        }

        let mut rle_pairs: Vec<(u16, u16)> = Vec::new();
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
            rle_pairs.push((run, pidx));
            i += run as usize;
        }

        let mut buf = Vec::with_capacity(256);
        buf.extend_from_slice(CHUNK_V2_MAGIC);
        buf.push(CHUNK_V2_VERSION);
        buf.extend_from_slice(&(palette.len() as u16).to_le_bytes());
        for s in &palette {
            let bytes = s.as_bytes();
            buf.extend_from_slice(&(bytes.len() as u16).to_le_bytes());
            buf.extend_from_slice(bytes);
        }

        buf.extend_from_slice(&(rle_pairs.len() as u32).to_le_bytes());
        for (run, pidx) in rle_pairs {
            buf.extend_from_slice(&run.to_le_bytes());
            buf.extend_from_slice(&pidx.to_le_bytes());
        }

        let light_bytes = light.unwrap_or(&[]);
        buf.extend_from_slice(&(light_bytes.len() as u32).to_le_bytes());
        buf.extend_from_slice(light_bytes);

        let state_bytes = state_meta.unwrap_or(&[]);
        buf.extend_from_slice(&(state_bytes.len() as u32).to_le_bytes());
        buf.extend_from_slice(state_bytes);

        let crc = crc32fast::hash(&buf);
        buf.extend_from_slice(&crc.to_le_bytes());
        Ok(buf)
    }

    pub fn decode_to_ids(
        bytes: &[u8],
        registry: &GameDataRegistry,
    ) -> Result<DecodedChunkV2, StorageError> {
        if bytes.len() < 4 + 1 + 2 + 4 + 4 + 4 + 4 {
            return Err(StorageError::Truncated);
        }
        if &bytes[0..4] != CHUNK_V2_MAGIC {
            return Err(StorageError::InvalidMagic);
        }
        if bytes[4] != CHUNK_V2_VERSION {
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

        let mut pos = 5usize;
        let palette_len = read_u16(payload, &mut pos)? as usize;
        let mut palette = Vec::with_capacity(palette_len);
        for _ in 0..palette_len {
            let slen = read_u16(payload, &mut pos)? as usize;
            let raw = read_slice(payload, &mut pos, slen)?;
            let key = std::str::from_utf8(raw)
                .map_err(|_| StorageError::UnknownResourceId("<invalid-utf8>".to_string()))?;
            let rid = ResourceId::parse(key)
                .map_err(|_| StorageError::UnknownResourceId(key.to_string()))?;
            let id = registry
                .block_id_by_rid(&rid)
                .ok_or_else(|| StorageError::UnknownResourceId(rid.to_string()))?;
            palette.push(id);
        }

        let rle_count = read_u32(payload, &mut pos)? as usize;
        let mut voxels = Vec::with_capacity(CHUNK_VOLUME);
        for _ in 0..rle_count {
            let run = read_u16(payload, &mut pos)? as usize;
            let pidx = read_u16(payload, &mut pos)?;
            let val = *palette
                .get(pidx as usize)
                .ok_or(StorageError::InvalidPaletteIndex(pidx))?;
            if voxels.len().saturating_add(run) > CHUNK_VOLUME {
                return Err(StorageError::InvalidVolume(
                    voxels.len().saturating_add(run),
                ));
            }
            voxels.resize(voxels.len() + run, val);
        }
        if voxels.len() != CHUNK_VOLUME {
            return Err(StorageError::InvalidVolume(voxels.len()));
        }

        let light_len = read_u32(payload, &mut pos)? as usize;
        let light = if light_len > 0 {
            Some(read_slice(payload, &mut pos, light_len)?.to_vec())
        } else {
            None
        };

        let state_len = read_u32(payload, &mut pos)? as usize;
        let state_meta = if state_len > 0 {
            Some(read_slice(payload, &mut pos, state_len)?.to_vec())
        } else {
            None
        };

        Ok(DecodedChunkV2 {
            voxels,
            light,
            state_meta,
        })
    }
}

#[derive(Debug, Clone)]
pub struct RegionStore {
    save_root: PathBuf,
}

impl RegionStore {
    pub fn new(save_root: impl Into<PathBuf>) -> Self {
        Self {
            save_root: save_root.into(),
        }
    }

    pub fn save_root(&self) -> &Path {
        &self.save_root
    }

    pub fn region_path(&self, dim: &ResourceId, cx: i32, cy: i32, cz: i32) -> PathBuf {
        let (coord, _) = RegionCoord::from_chunk(cx, cy, cz);
        RegionCoord::path_in_dimension(&self.save_root, dim, coord)
    }

    pub fn read_chunk(
        &self,
        dim: &ResourceId,
        cx: i32,
        cy: i32,
        cz: i32,
    ) -> Result<Option<Vec<u8>>, StorageError> {
        let (coord, slot) = RegionCoord::from_chunk(cx, cy, cz);
        let path = RegionCoord::path_in_dimension(&self.save_root, dim, coord);
        if !path.is_file() {
            return Ok(None);
        }
        let bytes = fs::read(&path)?;
        let slots = parse_region_file(&bytes)?;
        Ok(slots[slot].clone())
    }

    pub fn write_chunk(
        &self,
        dim: &ResourceId,
        cx: i32,
        cy: i32,
        cz: i32,
        payload: &[u8],
    ) -> Result<(), StorageError> {
        self.write_chunks_batch(dim, &[(cx, cy, cz, payload.to_vec())])
    }

    pub fn write_chunks_batch(
        &self,
        dim: &ResourceId,
        chunks: &[(i32, i32, i32, Vec<u8>)],
    ) -> Result<(), StorageError> {
        let mut grouped: HashMap<RegionCoord, Vec<(usize, Vec<u8>)>> = HashMap::new();
        for (cx, cy, cz, payload) in chunks {
            let (coord, slot) = RegionCoord::from_chunk(*cx, *cy, *cz);
            if slot >= REGION_SLOT_COUNT {
                return Err(StorageError::InvalidSlotIndex(slot));
            }
            grouped
                .entry(coord)
                .or_default()
                .push((slot, payload.clone()));
        }

        for (coord, updates) in grouped {
            let path = RegionCoord::path_in_dimension(&self.save_root, dim, coord);
            let mut slots: Vec<Option<Vec<u8>>> = if path.is_file() {
                let existing = fs::read(&path)?;
                parse_region_file(&existing)?
            } else {
                vec![None; REGION_SLOT_COUNT]
            };

            for (slot, payload) in updates {
                slots[slot] = Some(payload);
            }

            let encoded = encode_region_file(&slots)?;
            write_atomic_bytes(&path, &encoded)?;
        }

        Ok(())
    }
}

fn parse_region_file(bytes: &[u8]) -> Result<Vec<Option<Vec<u8>>>, StorageError> {
    if bytes.len() < REGION_HEADER_BYTES {
        return Err(StorageError::InvalidRegionHeader);
    }
    if &bytes[0..4] != REGION_MAGIC {
        return Err(StorageError::InvalidRegionHeader);
    }
    let version = u16::from_le_bytes([bytes[4], bytes[5]]);
    if version != REGION_VERSION {
        return Err(StorageError::UnsupportedVersion(version as u8));
    }
    let slot_count = u16::from_le_bytes([bytes[6], bytes[7]]) as usize;
    if slot_count != REGION_SLOT_COUNT {
        return Err(StorageError::InvalidRegionHeader);
    }

    let mut slots = vec![None; REGION_SLOT_COUNT];
    for (idx, slot_out) in slots.iter_mut().enumerate() {
        let base = 8 + idx * 12;
        let offset = u32::from_le_bytes(bytes[base..base + 4].try_into().unwrap()) as usize;
        let len = u32::from_le_bytes(bytes[base + 4..base + 8].try_into().unwrap()) as usize;
        let expected_crc = u32::from_le_bytes(bytes[base + 8..base + 12].try_into().unwrap());
        if len == 0 {
            continue;
        }
        if offset < REGION_HEADER_BYTES || offset.saturating_add(len) > bytes.len() {
            return Err(StorageError::Truncated);
        }
        let slice = &bytes[offset..offset + len];
        let actual_crc = crc32fast::hash(slice);
        if actual_crc != expected_crc {
            return Err(StorageError::CrcMismatch {
                expected: expected_crc,
                actual: actual_crc,
            });
        }
        *slot_out = Some(slice.to_vec());
    }
    Ok(slots)
}

fn encode_region_file(slots: &[Option<Vec<u8>>]) -> Result<Vec<u8>, StorageError> {
    if slots.len() != REGION_SLOT_COUNT {
        return Err(StorageError::InvalidRegionHeader);
    }
    let payload_total: usize = slots.iter().flatten().map(|v| v.len()).sum();
    let mut out = vec![0u8; REGION_HEADER_BYTES + payload_total];
    out[0..4].copy_from_slice(REGION_MAGIC);
    out[4..6].copy_from_slice(&REGION_VERSION.to_le_bytes());
    out[6..8].copy_from_slice(&(REGION_SLOT_COUNT as u16).to_le_bytes());

    let mut cursor = REGION_HEADER_BYTES;
    for (idx, slot) in slots.iter().enumerate() {
        let base = 8 + idx * 12;
        if let Some(payload) = slot {
            let len = payload.len();
            let crc = crc32fast::hash(payload);
            out[cursor..cursor + len].copy_from_slice(payload);
            out[base..base + 4].copy_from_slice(&(cursor as u32).to_le_bytes());
            out[base + 4..base + 8].copy_from_slice(&(len as u32).to_le_bytes());
            out[base + 8..base + 12].copy_from_slice(&crc.to_le_bytes());
            cursor += len;
        }
    }
    Ok(out)
}

fn write_atomic_bytes(path: &Path, bytes: &[u8]) -> Result<(), StorageError> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let tmp_path = path.with_extension("egr.tmp");
    {
        let mut f = File::create(&tmp_path)?;
        f.write_all(bytes)?;
        f.sync_all()?;
    }
    fs::rename(&tmp_path, path)?;
    Ok(())
}

fn read_u16(buf: &[u8], pos: &mut usize) -> Result<u16, StorageError> {
    if *pos + 2 > buf.len() {
        return Err(StorageError::Truncated);
    }
    let val = u16::from_le_bytes([buf[*pos], buf[*pos + 1]]);
    *pos += 2;
    Ok(val)
}

fn read_u32(buf: &[u8], pos: &mut usize) -> Result<u32, StorageError> {
    if *pos + 4 > buf.len() {
        return Err(StorageError::Truncated);
    }
    let val = u32::from_le_bytes([buf[*pos], buf[*pos + 1], buf[*pos + 2], buf[*pos + 3]]);
    *pos += 4;
    Ok(val)
}

fn read_slice<'a>(buf: &'a [u8], pos: &mut usize, len: usize) -> Result<&'a [u8], StorageError> {
    if pos.saturating_add(len) > buf.len() {
        return Err(StorageError::Truncated);
    }
    let slice = &buf[*pos..*pos + len];
    *pos += len;
    Ok(slice)
}
