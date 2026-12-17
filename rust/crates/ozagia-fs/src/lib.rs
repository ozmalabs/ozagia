//! Safe, root-relative bounded reads corresponding to Python `bounded_read.py`.
//! The Unix implementation uses descriptor-relative `openat` via rustix.

use std::io;
use std::path::Path;
#[cfg(unix)]
use std::path::{Component, PathBuf};

fn stable_error(message: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::Other, message)
}

#[cfg(unix)]
fn absolute_lexical(path: &Path) -> io::Result<PathBuf> {
    let absolute = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()?.join(path)
    };
    let mut out = PathBuf::new();
    for component in absolute.components() {
        match component {
            Component::Prefix(_) | Component::RootDir => out.push(component.as_os_str()),
            Component::CurDir => {}
            Component::ParentDir => {
                out.pop();
            }
            Component::Normal(part) => out.push(part),
        }
    }
    Ok(out)
}

#[cfg(unix)]
fn relative_parts(root: &Path, path: &Path) -> io::Result<(PathBuf, Vec<std::ffi::OsString>)> {
    let root = absolute_lexical(root)?;
    // pathlib.Path.absolute() does not resolve symlinks; retain lexical `..` in `path`.
    let path = if path.is_absolute() {
        path.to_path_buf()
    } else {
        std::env::current_dir()?.join(path)
    };
    let parts = match path.strip_prefix(&root) {
        Ok(p) => p,
        Err(_) => return Err(stable_error("path outside repository")),
    };
    let parts: Vec<_> = parts
        .components()
        .map(|c| c.as_os_str().to_os_string())
        .collect();
    if parts.is_empty() || parts.iter().any(|p| p == "..") {
        return Err(stable_error("invalid repository path"));
    }
    Ok((root, parts))
}

#[cfg(unix)]
mod unix_impl {
    use super::*;
    use rustix::fd::AsFd;
    use rustix::fs::{fstat, openat, Dir, FileType, Mode, OFlags, CWD};
    use std::os::fd::OwnedFd;

    fn open_directory_fd(root: &Path, path: &Path) -> io::Result<OwnedFd> {
        let (root, parts) = relative_parts(root, path)?;
        let mut fd = openat(
            CWD,
            "/",
            OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty(),
        )?;
        for component in root
            .components()
            .filter_map(|c| match c {
                Component::Normal(s) => Some(s),
                _ => None,
            })
            .chain(parts.iter().map(std::ffi::OsString::as_os_str))
        {
            fd = openat(
                &fd,
                component,
                OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
                Mode::empty(),
            )?;
        }
        Ok(fd)
    }

    pub fn read_dir_names(
        root: &Path,
        path: &Path,
        max_entries: usize,
    ) -> io::Result<Vec<std::ffi::OsString>> {
        use std::os::unix::ffi::OsStringExt;

        let fd = open_directory_fd(root, path)?;
        let mut dir = Dir::read_from(fd)?;
        let mut names = Vec::new();
        while let Some(entry) = dir.read() {
            let entry = entry?;
            let name = entry.file_name().to_bytes();
            if name == b"." || name == b".." {
                continue;
            }
            if names.len() >= max_entries {
                return Err(stable_error("directory entry limit exceeded"));
            }
            names.push(std::ffi::OsString::from_vec(name.to_vec()));
        }
        names.sort();
        Ok(names)
    }

    fn open_regular_fd(root: &Path, path: &Path) -> io::Result<OwnedFd> {
        let (root, parts) = relative_parts(root, path)?;
        let mut fd = openat(
            CWD,
            "/",
            OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty(),
        )?;
        for component in root
            .components()
            .filter_map(|c| match c {
                Component::Normal(s) => Some(s),
                _ => None,
            })
            .chain(
                parts[..parts.len() - 1]
                    .iter()
                    .map(std::ffi::OsString::as_os_str),
            )
        {
            let next = openat(
                &fd,
                component,
                OFlags::RDONLY | OFlags::DIRECTORY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
                Mode::empty(),
            )?;
            fd = next;
        }
        let leaf = parts.last().expect("validated nonempty path");
        let file = openat(
            &fd,
            leaf,
            OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::NONBLOCK | OFlags::CLOEXEC,
            Mode::empty(),
        )?;
        match FileType::from_raw_mode(fstat(file.as_fd())?.st_mode) {
            FileType::RegularFile => {}
            FileType::Directory => return Err(rustix::io::Errno::ISDIR.into()),
            _ => return Err(stable_error("not a regular file")),
        }
        Ok(file)
    }

    pub fn open_regular(root: &Path, path: &Path) -> io::Result<std::fs::File> {
        let fd = open_regular_fd(root, path)?;
        Ok(fd.into())
    }
}

#[cfg(unix)]
pub use unix_impl::open_regular;

/// List the immediate child names of a root-relative directory without
/// following symlinks. The caller must bound the result with `max_entries`.
/// Non-Unix platforms fail closed until a native no-follow implementation is
/// available.
pub fn read_dir_names(
    root: &Path,
    path: &Path,
    max_entries: usize,
) -> io::Result<Vec<std::ffi::OsString>> {
    #[cfg(unix)]
    {
        unix_impl::read_dir_names(root, path, max_entries)
    }
    #[cfg(not(unix))]
    {
        let _ = (root, path, max_entries);
        Err(stable_error("safe directory read unavailable"))
    }
}

#[cfg(not(unix))]
pub fn open_regular(_root: &Path, _path: &Path) -> io::Result<std::fs::File> {
    Err(stable_error("safe bounded read unavailable"))
}

/// Read at most `limit` bytes from a regular file below `root`.
#[derive(Debug)]
pub enum ReadError {
    Io(io::Error),
    IsDirectory { raw_os_error: i32 },
    NegativeLimit,
    ExceededLimit,
}

impl std::fmt::Display for ReadError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Io(err) => err.fmt(f),
            Self::IsDirectory { raw_os_error } => {
                io::Error::from_raw_os_error(*raw_os_error).fmt(f)
            }
            Self::NegativeLimit => f.write_str("negative read limit"),
            Self::ExceededLimit => f.write_str("file exceeds read limit"),
        }
    }
}
impl std::error::Error for ReadError {}
impl From<io::Error> for ReadError {
    fn from(err: io::Error) -> Self {
        #[cfg(unix)]
        if err.raw_os_error() == Some(rustix::io::Errno::ISDIR.raw_os_error()) {
            return Self::IsDirectory {
                raw_os_error: err.raw_os_error().expect("matched an OS error"),
            };
        }
        Self::Io(err)
    }
}

/// Distinguishes Python's `ValueError` conditions, preserves directory reads
/// as `IsDirectory`, and retains other filesystem errors as `Io`.
pub fn read_bytes(root: &Path, path: &Path, limit: i64) -> Result<Vec<u8>, ReadError> {
    if limit < 0 {
        return Err(ReadError::NegativeLimit);
    }
    let file = open_regular(root, path)?;
    let mut data = Vec::with_capacity((limit as usize).saturating_add(1).min(64 * 1024));
    file.take((limit as u64).saturating_add(1))
        .read_to_end(&mut data)?;
    if data.len() as u64 > limit as u64 {
        return Err(ReadError::ExceededLimit);
    }
    Ok(data)
}

use std::io::Read;

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static NEXT_TEMP: AtomicUsize = AtomicUsize::new(0);

    fn temp() -> PathBuf {
        let p = std::env::temp_dir().join(format!(
            "ozagia-bounded-{}-{}",
            std::process::id(),
            NEXT_TEMP.fetch_add(1, Ordering::Relaxed)
        ));
        let _ = fs::remove_dir_all(&p);
        fs::create_dir_all(&p).unwrap();
        p
    }
    fn unhex(s: &str) -> Vec<u8> {
        if s == "~" || s.is_empty() {
            return Vec::new();
        }
        s.as_bytes()
            .chunks_exact(2)
            .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
            .collect()
    }
    #[test]
    fn shared_fixtures() {
        let root = temp();
        fs::write(root.join("empty"), []).unwrap();
        fs::write(root.join("data"), b"abc").unwrap();
        for line in include_str!("../../../fixtures/bounded-read.tsv")
            .lines()
            .filter(|l| !l.is_empty() && !l.starts_with('#'))
        {
            let f: Vec<_> = line.split('|').collect();
            assert_eq!(f.len(), 5);
            let path = match f[0] {
                "outside" => root.parent().unwrap().join("outside"),
                "root_is_file" => root.clone(),
                _ => root.join(f[1]),
            };
            let limit: i64 = f[3].parse().unwrap();
            if f[0] == "outside" {
                fs::write(root.parent().unwrap().join("outside"), b"x").unwrap();
            }
            match f[4].strip_prefix("bytes:") {
                Some(hex) => assert_eq!(
                    read_bytes(&root, &path, limit).unwrap(),
                    unhex(hex),
                    "{line}"
                ),
                None if f[4].starts_with("error:") => {
                    let expected = &f[4][6..];
                    let actual = read_bytes(&root, &path, limit).unwrap_err().to_string();
                    assert_eq!(actual, expected, "{line}");
                }
                None if f[4] == "os-error" => assert!(
                    matches!(read_bytes(&root, &path, limit), Err(ReadError::Io(_))),
                    "{line}"
                ),
                _ => panic!("bad fixture {line}"),
            }
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            fs::create_dir(root.join("dir")).unwrap();
            fs::write(root.join("dir/file"), b"ok").unwrap();
            symlink(root.join("data"), root.join("leaf-link")).unwrap();
            symlink(root.join("dir"), root.join("dir-link")).unwrap();
            assert!(read_bytes(&root, &root.join("leaf-link"), 10).is_err());
            assert!(read_bytes(&root, &root.join("dir-link/file"), 10).is_err());
            let fifo = root.join("fifo");
            if std::process::Command::new("mkfifo")
                .arg(&fifo)
                .status()
                .map(|s| s.success())
                .unwrap_or(false)
            {
                assert_eq!(
                    read_bytes(&root, &fifo, 10).unwrap_err().to_string(),
                    "not a regular file"
                );
            }
            assert_eq!(
                open_regular(&root, &root.join("dir"))
                    .unwrap_err()
                    .raw_os_error(),
                Some(rustix::io::Errno::ISDIR.raw_os_error())
            );
        }
        fs::remove_dir_all(root).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn directory_listing_is_bounded_root_relative_and_no_follow() {
        use std::os::unix::fs::symlink;

        let root = temp();
        let directory = root.join("ozagia/apertures");
        fs::create_dir_all(&directory).unwrap();
        fs::write(directory.join("b.toml"), b"title = \"B\"").unwrap();
        fs::write(directory.join("a.toml"), b"title = \"A\"").unwrap();
        symlink(&directory, root.join("linked")).unwrap();

        assert_eq!(
            read_dir_names(&root, &directory, 2)
                .unwrap()
                .iter()
                .map(|name| name.to_str().unwrap())
                .collect::<Vec<_>>(),
            vec!["a.toml", "b.toml"]
        );
        assert_eq!(
            read_dir_names(&root, &directory, 1)
                .unwrap_err()
                .to_string(),
            "directory entry limit exceeded"
        );
        assert!(read_dir_names(&root, &root.join("linked"), 10).is_err());
        assert_eq!(
            read_dir_names(&root, &root.with_extension("outside"), 10)
                .unwrap_err()
                .to_string(),
            "path outside repository"
        );
    }

    #[cfg(unix)]
    #[test]
    fn ancestor_symlink_swap_never_reads_outside_file() {
        use std::os::unix::fs::symlink;
        use std::sync::{Arc, Barrier};
        use std::thread;

        let root = temp();
        let outside = root.with_extension("outside");
        let swap = root.join("swap");
        fs::create_dir_all(&swap).unwrap();
        fs::create_dir_all(&outside).unwrap();
        fs::write(swap.join("file"), b"inside").unwrap();
        fs::write(outside.join("file"), b"outside").unwrap();

        let barrier = Arc::new(Barrier::new(2));
        let writer_barrier = Arc::clone(&barrier);
        let writer_root = root.clone();
        let writer_outside = outside.clone();
        let swaps = thread::spawn(move || {
            writer_barrier.wait();
            let mut count = 0;
            for _ in 0..500 {
                if fs::rename(writer_root.join("swap"), writer_root.join("held")).is_err() {
                    thread::yield_now();
                    continue;
                }
                if symlink(&writer_outside, writer_root.join("swap")).is_ok() {
                    count += 1;
                    thread::yield_now();
                    let _ = fs::remove_file(writer_root.join("swap"));
                }
                let _ = fs::rename(writer_root.join("held"), writer_root.join("swap"));
            }
            count
        });

        barrier.wait();
        for _ in 0..10_000 {
            match read_bytes(&root, Path::new("swap/file"), 16) {
                Ok(bytes) => assert_eq!(bytes, b"inside"),
                Err(ReadError::Io(_)) => {}
                Err(other) => panic!("unexpected bounded-read error: {other}"),
            }
            thread::yield_now();
        }
        assert!(swaps.join().unwrap() > 0, "symlink swap did not run");
        fs::remove_dir_all(root).unwrap();
        fs::remove_dir_all(outside).unwrap();
    }
}
