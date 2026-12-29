use std::fmt;
use std::str::FromStr;

use serde::{Deserialize, Deserializer, Serialize, Serializer};

use crate::registry::DataError;

pub const DEFAULT_NAMESPACE: &str = "everyones_game";

/// Validated namespaced identifier (`<namespace>:<path>`), defaulting to `everyones_game`.
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub struct ResourceId {
    full: String,
    colon_idx: usize,
}

impl ResourceId {
    pub fn new(namespace: &str, path: &str) -> Result<Self, DataError> {
        let raw = format!("{namespace}:{path}");
        validate_namespace(namespace, &raw)?;
        validate_path(path, &raw)?;
        let colon_idx = namespace.len();
        Ok(Self {
            full: raw,
            colon_idx,
        })
    }

    pub fn parse(raw: &str) -> Result<Self, DataError> {
        if let Some((ns, path)) = raw.split_once(':') {
            if path.contains(':') {
                return Err(DataError::InvalidResourceId {
                    raw: raw.to_string(),
                    reason: "multiple ':' separators".to_string(),
                });
            }
            Self::new(ns, path)
        } else {
            Self::new(DEFAULT_NAMESPACE, raw)
        }
    }

    pub fn parse_tag(raw: &str) -> Result<Self, DataError> {
        let stripped = raw.strip_prefix('#').unwrap_or(raw);
        Self::parse(stripped)
    }

    #[inline]
    pub fn as_str(&self) -> &str {
        &self.full
    }

    #[inline]
    pub fn namespace(&self) -> &str {
        &self.full[..self.colon_idx]
    }

    #[inline]
    pub fn path(&self) -> &str {
        &self.full[self.colon_idx + 1..]
    }

    #[inline]
    pub fn short_key(&self) -> &str {
        if self.is_default_namespace() {
            self.path()
        } else {
            self.as_str()
        }
    }

    #[inline]
    pub fn is_default_namespace(&self) -> bool {
        self.namespace() == DEFAULT_NAMESPACE
    }
}

impl fmt::Display for ResourceId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

impl FromStr for ResourceId {
    type Err = DataError;

    fn from_str(s: &str) -> Result<Self, Self::Err> {
        Self::parse(s)
    }
}

impl Serialize for ResourceId {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        serializer.serialize_str(self.as_str())
    }
}

impl<'de> Deserialize<'de> for ResourceId {
    fn deserialize<D: Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        let raw = String::deserialize(deserializer)?;
        Self::parse(&raw).map_err(serde::de::Error::custom)
    }
}

fn validate_namespace(ns: &str, raw: &str) -> Result<(), DataError> {
    if ns.is_empty() {
        return Err(DataError::InvalidResourceId {
            raw: raw.to_string(),
            reason: "empty namespace".to_string(),
        });
    }
    if ns == "." || ns == ".." || ns.contains("..") {
        return Err(DataError::InvalidResourceId {
            raw: raw.to_string(),
            reason: "invalid path traversal in namespace".to_string(),
        });
    }
    if !ns
        .bytes()
        .all(|b| matches!(b, b'a'..=b'z' | b'0'..=b'9' | b'_' | b'-' | b'.'))
    {
        return Err(DataError::InvalidResourceId {
            raw: raw.to_string(),
            reason: "invalid character in namespace".to_string(),
        });
    }
    Ok(())
}

fn validate_path(path: &str, raw: &str) -> Result<(), DataError> {
    if path.is_empty() {
        return Err(DataError::InvalidResourceId {
            raw: raw.to_string(),
            reason: "empty path".to_string(),
        });
    }
    if path.starts_with('/') || path.ends_with('/') || path.contains("//") || path.contains("..") {
        return Err(DataError::InvalidResourceId {
            raw: raw.to_string(),
            reason: "invalid '/' or '..' in path".to_string(),
        });
    }
    if !path
        .bytes()
        .all(|b| matches!(b, b'a'..=b'z' | b'0'..=b'9' | b'_' | b'-' | b'.' | b'/'))
    {
        return Err(DataError::InvalidResourceId {
            raw: raw.to_string(),
            reason: "invalid character in path".to_string(),
        });
    }
    Ok(())
}

impl schemars::JsonSchema for ResourceId {
    fn schema_name() -> String {
        "ResourceId".to_string()
    }

    fn json_schema(gen: &mut schemars::gen::SchemaGenerator) -> schemars::schema::Schema {
        String::json_schema(gen)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_dot_and_dotdot_namespaces() {
        assert!(ResourceId::parse(".:air").is_err());
        assert!(ResourceId::parse("..:escape").is_err());
        assert!(ResourceId::parse("foo..bar:air").is_err());
        assert!(ResourceId::parse("everyones_game:air").is_ok());
    }
}
