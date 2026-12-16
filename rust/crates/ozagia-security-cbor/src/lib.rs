//! Strict, bounded decoder for the CBOR subset used by WebAuthn.
//! This crate is opt-in and has no I/O, unsafe code, or production callers.
use std::collections::HashSet;

pub const MAX_DEPTH: usize = 8;
pub const MAX_ITEMS: usize = 1024;
pub const MAX_BYTES: usize = 16_384;

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Value {
    Integer(i128),
    Bytes(Vec<u8>),
    Text(String),
    Array(Vec<Value>),
    Map(Vec<(Key, Value)>),
    Bool(bool),
    Null,
}
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum Key {
    Integer(i128),
    Text(String),
    Bytes(Vec<u8>),
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CborError(pub &'static str);
impl std::fmt::Display for CborError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(self.0)
    }
}
impl std::error::Error for CborError {}
type Result<T> = std::result::Result<T, CborError>;

pub fn decode(data: &[u8]) -> Result<Value> {
    let (value, end) = decode_prefix(data)?;
    if end != data.len() {
        return Err(CborError("trailing bytes after the CBOR value"));
    }
    Ok(value)
}
pub fn decode_prefix(data: &[u8]) -> Result<(Value, usize)> {
    if data.len() > MAX_BYTES {
        return Err(CborError("CBOR input exceeds its size bound"));
    }
    let mut reader = Reader {
        data,
        pos: 0,
        items: 0,
    };
    let value = reader.item(0)?;
    Ok((value, reader.pos))
}
struct Reader<'a> {
    data: &'a [u8],
    pos: usize,
    items: usize,
}
impl Reader<'_> {
    fn take(&mut self, n: usize) -> Result<&[u8]> {
        if n > self.data.len().saturating_sub(self.pos) {
            return Err(CborError("CBOR value is truncated"));
        }
        let start = self.pos;
        self.pos += n;
        Ok(&self.data[start..self.pos])
    }
    fn argument(&mut self, info: u8) -> Result<u64> {
        match info {
            n @ 0..=23 => Ok(n as u64),
            24 => Ok(self.take(1)?[0] as u64),
            25 => Ok(u16::from_be_bytes(self.take(2)?.try_into().unwrap()) as u64),
            26 => Ok(u32::from_be_bytes(self.take(4)?.try_into().unwrap()) as u64),
            27 => Ok(u64::from_be_bytes(self.take(8)?.try_into().unwrap())),
            31 => Err(CborError("indefinite lengths are not accepted")),
            _ => Err(CborError("reserved CBOR additional information")),
        }
    }
    fn length(&mut self, info: u8) -> Result<usize> {
        let n = self.argument(info)?;
        if n > self.data.len().saturating_sub(self.pos) as u64 {
            return Err(CborError("CBOR length exceeds the remaining input"));
        }
        Ok(n as usize)
    }
    fn count(&mut self, info: u8) -> Result<usize> {
        let n = self.argument(info)?;
        if n > self.data.len().saturating_sub(self.pos) as u64 {
            return Err(CborError("CBOR count exceeds the remaining input"));
        }
        Ok(n as usize)
    }
    fn item(&mut self, depth: usize) -> Result<Value> {
        if depth > MAX_DEPTH {
            return Err(CborError("CBOR nesting is too deep"));
        }
        self.items += 1;
        if self.items > MAX_ITEMS {
            return Err(CborError("CBOR value has too many items"));
        }
        let h = self.take(1)?[0];
        let (major, info) = (h >> 5, h & 31);
        match major {
            0 => Ok(Value::Integer(self.argument(info)? as i128)),
            1 => Ok(Value::Integer(-1 - self.argument(info)? as i128)),
            2 => {
                let n = self.length(info)?;
                Ok(Value::Bytes(self.take(n)?.to_vec()))
            }
            3 => {
                let n = self.length(info)?;
                let s = std::str::from_utf8(self.take(n)?)
                    .map_err(|_| CborError("text string is not UTF-8"))?;
                Ok(Value::Text(s.to_owned()))
            }
            4 => {
                let n = self.count(info)?;
                let mut v = Vec::with_capacity(n);
                for _ in 0..n {
                    v.push(self.item(depth + 1)?);
                }
                Ok(Value::Array(v))
            }
            5 => {
                let n = self.count(info)?;
                let mut m = Vec::with_capacity(n);
                let mut seen = HashSet::new();
                for _ in 0..n {
                    let k = self.item(depth + 1)?;
                    let key = match k {
                        Value::Integer(v) => Key::Integer(v),
                        Value::Text(v) => Key::Text(v),
                        Value::Bytes(v) => Key::Bytes(v),
                        _ => return Err(CborError("map keys must be integers, text or bytes")),
                    };
                    if !seen.insert(key.clone()) {
                        return Err(CborError("duplicate map key"));
                    }
                    let val = self.item(depth + 1)?;
                    m.push((key, val));
                }
                Ok(Value::Map(m))
            }
            6 => Err(CborError("CBOR tags are not accepted")),
            _ => match info {
                20 => Ok(Value::Bool(false)),
                21 => Ok(Value::Bool(true)),
                22 => Ok(Value::Null),
                _ => Err(CborError("unsupported CBOR simple value or float")),
            },
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn hex(s: &str) -> Vec<u8> {
        s.as_bytes()
            .chunks_exact(2)
            .map(|p| u8::from_str_radix(std::str::from_utf8(p).unwrap(), 16).unwrap())
            .collect()
    }
    #[test]
    fn shared_tsv_fixtures() {
        for line in include_str!("../../../fixtures/security-cbor.tsv")
            .lines()
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            let f: Vec<_> = line.split('|').collect();
            assert_eq!(f.len(), 4, "{line}");
            let bytes = hex(f[1]);
            let result = if f[0] == "prefix" {
                decode_prefix(&bytes).map(|(v, n)| format!("{n};{}", normalized(&v)))
            } else {
                decode(&bytes).map(|v| normalized(&v))
            };
            if f[2] == "error" {
                assert_eq!(result.unwrap_err().0, f[3], "{line}");
            } else {
                assert_eq!(result.unwrap(), f[3], "{line}");
            }
        }
    }
    #[test]
    fn boundaries_and_python_key_semantics() {
        let mut exact_depth = vec![0x81; MAX_DEPTH];
        exact_depth.push(0);
        assert!(decode(&exact_depth).is_ok());
        let mut exact_items = vec![0x99, 0x03, 0xff]; // array of MAX_ITEMS - 1
        exact_items.extend(std::iter::repeat(0).take(MAX_ITEMS - 1));
        match decode(&exact_items).unwrap() {
            Value::Array(items) => assert_eq!(items.len(), MAX_ITEMS - 1),
            other => panic!("expected array, got {other:?}"),
        }
        assert_eq!(
            decode(&[0x1b, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff]),
            Ok(Value::Integer(u64::MAX as i128))
        );
        assert_eq!(
            decode(&[0x3b, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff]),
            Ok(Value::Integer(-1 - (u64::MAX as i128)))
        );
        assert_eq!(
            decode(&[0xa2, 0xf5, 0, 0, 1]),
            Err(CborError("map keys must be integers, text or bytes"))
        );
    }
}

#[cfg(test)]
fn normalized(value: &Value) -> String {
    match value {
        Value::Integer(n) => format!("i:{n}"),
        Value::Bytes(b) => format!(
            "b:{}",
            b.iter().map(|x| format!("{x:02x}")).collect::<String>()
        ),
        Value::Text(s) => format!("t:{}", hex(s.as_bytes())),
        Value::Array(items) => format!(
            "a:[{}]",
            items.iter().map(normalized).collect::<Vec<_>>().join(",")
        ),
        Value::Map(items) => format!(
            "m:{{{}}}",
            items
                .iter()
                .map(|(k, v)| format!(
                    "{}={}",
                    match k {
                        Key::Integer(n) => format!("i:{n}"),
                        Key::Text(s) => format!("t:{}", hex(s.as_bytes())),
                        Key::Bytes(b) => format!(
                            "b:{}",
                            b.iter().map(|x| format!("{x:02x}")).collect::<String>()
                        ),
                    },
                    normalized(v)
                ))
                .collect::<Vec<_>>()
                .join(",")
        ),
        Value::Bool(b) => format!("bool:{b}"),
        Value::Null => "null".to_owned(),
    }
}

#[cfg(test)]
fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}
