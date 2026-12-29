use std::collections::{BTreeSet, HashMap, HashSet};

use serde::{Deserialize, Serialize};

use crate::registry::DataError;
use crate::resource_id::ResourceId;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TagKind {
    Block,
    Item,
    Biome,
    Entity,
}

impl TagKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Block => "blocks",
            Self::Item => "items",
            Self::Biome => "biomes",
            Self::Entity => "entities",
        }
    }
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct TagFileEntry {
    pub tag: ResourceId,
    #[serde(default)]
    pub replace: bool,
    pub values: Vec<String>,
}

#[derive(Debug, Clone, Default)]
pub struct TagRegistry {
    blocks: HashMap<ResourceId, BTreeSet<ResourceId>>,
    items: HashMap<ResourceId, BTreeSet<ResourceId>>,
    biomes: HashMap<ResourceId, BTreeSet<ResourceId>>,
    entities: HashMap<ResourceId, BTreeSet<ResourceId>>,
}

impl TagRegistry {
    pub fn from_resolved(
        blocks: HashMap<ResourceId, BTreeSet<ResourceId>>,
        items: HashMap<ResourceId, BTreeSet<ResourceId>>,
        biomes: HashMap<ResourceId, BTreeSet<ResourceId>>,
        entities: HashMap<ResourceId, BTreeSet<ResourceId>>,
    ) -> Self {
        Self {
            blocks,
            items,
            biomes,
            entities,
        }
    }

    fn map_for(&self, kind: TagKind) -> &HashMap<ResourceId, BTreeSet<ResourceId>> {
        match kind {
            TagKind::Block => &self.blocks,
            TagKind::Item => &self.items,
            TagKind::Biome => &self.biomes,
            TagKind::Entity => &self.entities,
        }
    }

    pub fn contains(&self, kind: TagKind, tag: &ResourceId, target: &ResourceId) -> bool {
        self.map_for(kind)
            .get(tag)
            .is_some_and(|set| set.contains(target))
    }

    pub fn members(&self, kind: TagKind, tag: &ResourceId) -> Option<&BTreeSet<ResourceId>> {
        self.map_for(kind).get(tag)
    }

    pub fn has_tag(&self, kind: TagKind, tag: &ResourceId) -> bool {
        self.map_for(kind).contains_key(tag)
    }

    pub fn tag_count(&self, kind: TagKind) -> usize {
        self.map_for(kind).len()
    }
}

pub fn resolve_kind(
    kind: TagKind,
    raw: &HashMap<ResourceId, Vec<String>>,
    valid_ids: &HashSet<ResourceId>,
) -> Result<HashMap<ResourceId, BTreeSet<ResourceId>>, DataError> {
    let mut resolved: HashMap<ResourceId, BTreeSet<ResourceId>> = HashMap::with_capacity(raw.len());
    let mut visiting: HashSet<ResourceId> = HashSet::new();

    for tag in raw.keys() {
        resolve_one(kind, tag, raw, valid_ids, &mut visiting, &mut resolved)?;
    }

    Ok(resolved)
}

fn resolve_one(
    kind: TagKind,
    tag: &ResourceId,
    raw: &HashMap<ResourceId, Vec<String>>,
    valid_ids: &HashSet<ResourceId>,
    visiting: &mut HashSet<ResourceId>,
    resolved: &mut HashMap<ResourceId, BTreeSet<ResourceId>>,
) -> Result<BTreeSet<ResourceId>, DataError> {
    if let Some(existing) = resolved.get(tag) {
        return Ok(existing.clone());
    }
    if !visiting.insert(tag.clone()) {
        return Err(DataError::CyclicTag {
            kind: kind.as_str(),
            tag: tag.to_string(),
        });
    }

    let entries = raw.get(tag).ok_or_else(|| DataError::MissingReference {
        from: format!("tag:{}:{}", kind.as_str(), tag),
        target: format!("tag:{}:{}", kind.as_str(), tag),
    })?;

    let mut members = BTreeSet::new();
    for val in entries {
        if let Some(nested_raw) = val.strip_prefix('#') {
            let nested_tag = ResourceId::parse_tag(nested_raw)?;
            if !raw.contains_key(&nested_tag) {
                return Err(DataError::MissingReference {
                    from: format!("tag:{}:{}", kind.as_str(), tag),
                    target: format!("tag:{}:{}", kind.as_str(), nested_tag),
                });
            }
            let sub = resolve_one(kind, &nested_tag, raw, valid_ids, visiting, resolved)?;
            members.extend(sub);
        } else {
            let rid = ResourceId::parse(val)?;
            if !valid_ids.contains(&rid) {
                return Err(DataError::MissingReference {
                    from: format!("tag:{}:{}", kind.as_str(), tag),
                    target: format!("{}:{}", kind.as_str(), rid),
                });
            }
            members.insert(rid);
        }
    }

    visiting.remove(tag);
    resolved.insert(tag.clone(), members.clone());
    Ok(members)
}
