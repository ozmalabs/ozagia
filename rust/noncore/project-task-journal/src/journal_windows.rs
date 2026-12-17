//! Windows handle-relative journal storage.
//!
//! The parent path is pinned one component at a time with reparse points
//! rejected and delete sharing denied. The final parent and journal files are
//! restricted to the current token owner. Windows has no portable directory
//! entry flush operation, so successful file flush does not claim power-loss
//! durability for creation of a new journal name.

use super::Error;
use std::ffi::OsStr;
use std::io;
use std::mem::size_of;
use std::os::windows::ffi::OsStrExt;
use std::os::windows::io::{AsRawHandle, FromRawHandle, IntoRawHandle, OwnedHandle, RawHandle};
use std::path::{Component, Path};
use windows_sys::Wdk::Foundation::OBJECT_ATTRIBUTES;
use windows_sys::Wdk::Storage::FileSystem::{
    NtCreateFile, FILE_DIRECTORY_FILE, FILE_NON_DIRECTORY_FILE, FILE_OPEN, FILE_OPEN_IF,
    FILE_OPEN_REPARSE_POINT, FILE_SYNCHRONOUS_IO_NONALERT,
};
use windows_sys::Win32::Foundation::{
    CloseHandle, LocalFree, RtlNtStatusToDosError, HANDLE, UNICODE_STRING,
};
use windows_sys::Win32::Security::Authorization::{
    GetSecurityInfo, SetSecurityInfo, SE_FILE_OBJECT,
};
use windows_sys::Win32::Security::{
    AclSizeInformation, AddAccessAllowedAceEx, CreateWellKnownSid, EqualSid, GetAce,
    GetAclInformation, GetLengthSid, GetTokenInformation, InitializeAcl,
    InitializeSecurityDescriptor, IsValidSid, SetSecurityDescriptorControl,
    SetSecurityDescriptorDacl, TokenUser, WinBuiltinAdministratorsSid, WinLocalSystemSid,
    ACCESS_ALLOWED_ACE, ACL, ACL_REVISION, ACL_SIZE_INFORMATION, DACL_SECURITY_INFORMATION,
    OWNER_SECURITY_INFORMATION, PROTECTED_DACL_SECURITY_INFORMATION, SECURITY_DESCRIPTOR,
    SE_DACL_PROTECTED, TOKEN_QUERY, TOKEN_USER,
};
use windows_sys::Win32::Storage::FileSystem::{
    FileAttributeTagInfo, GetFileInformationByHandle, GetFileInformationByHandleEx, GetFileType,
    BY_HANDLE_FILE_INFORMATION, DELETE, FILE_ADD_FILE, FILE_ADD_SUBDIRECTORY, FILE_APPEND_DATA,
    FILE_ATTRIBUTE_DIRECTORY, FILE_ATTRIBUTE_REPARSE_POINT, FILE_ATTRIBUTE_TAG_INFO,
    FILE_DELETE_CHILD, FILE_READ_ATTRIBUTES, FILE_READ_DATA, FILE_SHARE_READ, FILE_SHARE_WRITE,
    FILE_TRAVERSE, FILE_TYPE_DISK, FILE_WRITE_ATTRIBUTES, FILE_WRITE_DATA, READ_CONTROL,
    SYNCHRONIZE, WRITE_DAC, WRITE_OWNER,
};
use windows_sys::Win32::System::Threading::{GetCurrentProcess, OpenProcessToken};
use windows_sys::Win32::System::IO::IO_STATUS_BLOCK;

const OBJ_CASE_INSENSITIVE: u32 = 0x40;
const FILE_ALL_ACCESS: u32 = 0x001f_01ff;

fn nt_error(status: i32) -> io::Error {
    io::Error::from_raw_os_error(unsafe { RtlNtStatusToDosError(status) } as i32)
}

fn map_io(error: io::Error) -> Error {
    if matches!(error.raw_os_error(), Some(2 | 3)) {
        Error::NotFound
    } else {
        Error::Io(format!("win32 error {:?}: {error}", error.raw_os_error()))
    }
}

fn wide(value: &OsStr) -> Vec<u16> {
    value.encode_wide().collect()
}

fn safe_component(value: &OsStr) -> Result<Vec<u16>, Error> {
    let value = wide(value);
    if value.is_empty()
        || value.len() > u16::MAX as usize / 2
        || value
            .iter()
            .any(|ch| *ch == 0 || *ch == b'\\' as u16 || *ch == b'/' as u16 || *ch == b':' as u16)
    {
        return Err(Error::InvalidPath);
    }
    Ok(value)
}

struct OwnerAcl {
    acl: Vec<u8>,
    descriptor: Vec<u64>,
    owner_sid: Vec<u8>,
    system_sid: Vec<u8>,
    administrators_sid: Vec<u8>,
}

impl OwnerAcl {
    fn current() -> Result<Self, Error> {
        let mut token: HANDLE = std::ptr::null_mut();
        if unsafe { OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut token) } == 0 {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        struct Token(HANDLE);
        impl Drop for Token {
            fn drop(&mut self) {
                unsafe { CloseHandle(self.0) };
            }
        }
        let token = Token(token);
        let mut needed = 0;
        unsafe {
            GetTokenInformation(token.0, TokenUser, std::ptr::null_mut(), 0, &mut needed);
        }
        if needed < size_of::<usize>() as u32 {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        let mut user = vec![0u64; (needed as usize + 7) / 8];
        if unsafe {
            GetTokenInformation(
                token.0,
                TokenUser,
                user.as_mut_ptr() as *mut _,
                needed,
                &mut needed,
            )
        } == 0
        {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        let sid = unsafe { (*(user.as_ptr() as *const TOKEN_USER)).User.Sid };
        let sid_len = unsafe { GetLengthSid(sid) } as usize;
        if sid_len == 0 {
            return Err(Error::Io("current user SID is invalid".into()));
        }
        let owner_sid = unsafe { std::slice::from_raw_parts(sid as *const u8, sid_len) }.to_vec();
        let mut acl = vec![0u8; 1024];
        let acl_ptr = acl.as_mut_ptr() as *mut ACL;
        if unsafe { InitializeAcl(acl_ptr, acl.len() as u32, ACL_REVISION) } == 0
            || unsafe { AddAccessAllowedAceEx(acl_ptr, ACL_REVISION, 0, FILE_ALL_ACCESS, sid) } == 0
        {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        let mut descriptor = vec![0u64; (size_of::<SECURITY_DESCRIPTOR>() + 7) / 8];
        let sd = descriptor.as_mut_ptr() as *mut SECURITY_DESCRIPTOR;
        if unsafe { InitializeSecurityDescriptor(sd as *mut _, 1) } == 0
            || unsafe { SetSecurityDescriptorDacl(sd as *mut _, 1, acl_ptr, 0) } == 0
            || unsafe {
                SetSecurityDescriptorControl(sd as *mut _, SE_DACL_PROTECTED, SE_DACL_PROTECTED)
            } == 0
        {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        Ok(Self {
            acl,
            descriptor,
            owner_sid,
            system_sid: Self::well_known_sid(WinLocalSystemSid)?,
            administrators_sid: Self::well_known_sid(WinBuiltinAdministratorsSid)?,
        })
    }

    fn well_known_sid(kind: i32) -> Result<Vec<u8>, Error> {
        let mut sid = vec![0u64; 8];
        let mut bytes = (sid.len() * size_of::<u64>()) as u32;
        if unsafe {
            CreateWellKnownSid(
                kind,
                std::ptr::null_mut(),
                sid.as_mut_ptr() as *mut _,
                &mut bytes,
            )
        } == 0
        {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        sid.truncate((bytes as usize + 7) / 8);
        Ok(unsafe {
            std::slice::from_raw_parts(sid.as_ptr() as *const u8, bytes as usize).to_vec()
        })
    }

    fn descriptor_ptr(&self) -> *mut core::ffi::c_void {
        self.descriptor.as_ptr() as *mut core::ffi::c_void
    }

    fn apply(&self, handle: HANDLE) -> Result<(), Error> {
        self.validate_owner(handle)?;
        let status = unsafe {
            SetSecurityInfo(
                handle,
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                self.acl.as_ptr() as *const ACL,
                std::ptr::null(),
            )
        };
        if status != 0 {
            return Err(Error::Io(
                io::Error::from_raw_os_error(status as i32).to_string(),
            ));
        }
        Ok(())
    }

    fn validate_owner(&self, handle: HANDLE) -> Result<(), Error> {
        let mut owner: *mut core::ffi::c_void = std::ptr::null_mut();
        let mut descriptor: *mut core::ffi::c_void = std::ptr::null_mut();
        let status = unsafe {
            GetSecurityInfo(
                handle,
                SE_FILE_OBJECT,
                OWNER_SECURITY_INFORMATION,
                &mut owner,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                std::ptr::null_mut(),
                &mut descriptor,
            )
        };
        if status != 0 {
            return Err(Error::Io(
                io::Error::from_raw_os_error(status as i32).to_string(),
            ));
        }
        struct SecurityDescriptor(*mut core::ffi::c_void);
        impl Drop for SecurityDescriptor {
            fn drop(&mut self) {
                if !self.0.is_null() {
                    unsafe { LocalFree(self.0) };
                }
            }
        }
        let _descriptor = SecurityDescriptor(descriptor);
        if owner.is_null() || unsafe { IsValidSid(owner) } == 0 {
            return Err(Error::InvalidPath);
        }
        let trusted = [&self.owner_sid, &self.system_sid, &self.administrators_sid]
            .iter()
            .any(|sid| unsafe { EqualSid(owner, sid.as_ptr() as *mut core::ffi::c_void) != 0 });
        if !trusted {
            return Err(Error::InvalidPath);
        }
        Ok(())
    }

    /// Reject directories where another user can create, replace, or remove
    /// journal entries. SYSTEM and local administrators are trusted owners of
    /// the machine-level filesystem boundary, matching root-owned Unix paths.
    fn validate_directory(&self, handle: HANDLE) -> Result<(), Error> {
        let mut dacl: *mut ACL = std::ptr::null_mut();
        let mut owner: *mut core::ffi::c_void = std::ptr::null_mut();
        let mut descriptor: *mut core::ffi::c_void = std::ptr::null_mut();
        let status = unsafe {
            GetSecurityInfo(
                handle,
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | OWNER_SECURITY_INFORMATION,
                &mut owner,
                std::ptr::null_mut(),
                &mut dacl,
                std::ptr::null_mut(),
                &mut descriptor,
            )
        };
        if status != 0 {
            return Err(Error::Io(
                io::Error::from_raw_os_error(status as i32).to_string(),
            ));
        }
        struct SecurityDescriptor(*mut core::ffi::c_void);
        impl Drop for SecurityDescriptor {
            fn drop(&mut self) {
                if !self.0.is_null() {
                    unsafe { LocalFree(self.0) };
                }
            }
        }
        let _descriptor = SecurityDescriptor(descriptor);
        if dacl.is_null() || owner.is_null() {
            return Err(Error::InvalidPath);
        }
        if unsafe { IsValidSid(owner) } == 0
            || ![&self.owner_sid, &self.system_sid, &self.administrators_sid]
                .iter()
                .any(|trusted| unsafe {
                    EqualSid(owner, trusted.as_ptr() as *mut core::ffi::c_void) != 0
                })
        {
            return Err(Error::InvalidPath);
        }
        let mut info: ACL_SIZE_INFORMATION = unsafe { std::mem::zeroed() };
        if unsafe {
            GetAclInformation(
                dacl,
                &mut info as *mut _ as *mut _,
                size_of::<ACL_SIZE_INFORMATION>() as u32,
                AclSizeInformation,
            )
        } == 0
        {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        const ACCESS_ALLOWED_ACE_TYPE: u8 = 0;
        const ACE_INHERIT_ONLY_ACE: u8 = 0x08;
        const GENERIC_WRITE: u32 = 0x4000_0000;
        const GENERIC_ALL: u32 = 0x1000_0000;
        let dangerous = FILE_ADD_FILE
            | FILE_ADD_SUBDIRECTORY
            | FILE_APPEND_DATA
            | FILE_DELETE_CHILD
            | FILE_WRITE_ATTRIBUTES
            | DELETE
            | WRITE_DAC
            | WRITE_OWNER
            | GENERIC_WRITE
            | GENERIC_ALL;
        for index in 0..info.AceCount {
            let mut raw_ace: *mut core::ffi::c_void = std::ptr::null_mut();
            if unsafe { GetAce(dacl, index, &mut raw_ace) } == 0 || raw_ace.is_null() {
                return Err(Error::InvalidPath);
            }
            let header = unsafe { &*(raw_ace as *const windows_sys::Win32::Security::ACE_HEADER) };
            if header.AceType != ACCESS_ALLOWED_ACE_TYPE {
                // Deny, audit and mandatory-label entries cannot grant the
                // directory mutation rights checked here. Unknown ACE forms
                // fail closed because callback/object ACEs can grant rights.
                if !matches!(header.AceType, 1 | 2 | 3 | 17) {
                    return Err(Error::InvalidPath);
                }
                continue;
            }
            if header.AceFlags & ACE_INHERIT_ONLY_ACE != 0 {
                continue;
            }
            let ace = unsafe { &*(raw_ace as *const ACCESS_ALLOWED_ACE) };
            if ace.Mask & dangerous == 0 {
                continue;
            }
            let sid = std::ptr::addr_of!(ace.SidStart) as *mut core::ffi::c_void;
            if unsafe { IsValidSid(sid) } == 0 {
                return Err(Error::InvalidPath);
            }
            let trusted = [&self.owner_sid, &self.system_sid, &self.administrators_sid]
                .iter()
                .any(|trusted| unsafe {
                    EqualSid(sid, trusted.as_ptr() as *mut core::ffi::c_void) != 0
                });
            if !trusted {
                return Err(Error::InvalidPath);
            }
        }
        Ok(())
    }
}

fn open_relative(
    parent: HANDLE,
    name: &[u16],
    directory: bool,
    create: bool,
    access: u32,
    share: u32,
    security_descriptor: *mut core::ffi::c_void,
) -> Result<(OwnedHandle, bool), Error> {
    if name.is_empty() || name.len() > u16::MAX as usize / 2 {
        return Err(Error::InvalidPath);
    }
    let mut name = name.to_vec();
    let mut unicode = UNICODE_STRING {
        Length: (name.len() * 2) as u16,
        MaximumLength: (name.len() * 2) as u16,
        Buffer: name.as_mut_ptr(),
    };
    let attrs = OBJECT_ATTRIBUTES {
        Length: size_of::<OBJECT_ATTRIBUTES>() as u32,
        RootDirectory: parent,
        ObjectName: &mut unicode,
        Attributes: OBJ_CASE_INSENSITIVE,
        SecurityDescriptor: security_descriptor,
        SecurityQualityOfService: std::ptr::null(),
    };
    let mut handle: HANDLE = std::ptr::null_mut();
    let mut iosb: IO_STATUS_BLOCK = unsafe { std::mem::zeroed() };
    let status = unsafe {
        NtCreateFile(
            &mut handle,
            access,
            &attrs,
            &mut iosb,
            std::ptr::null(),
            0,
            share,
            if create { FILE_OPEN_IF } else { FILE_OPEN },
            FILE_OPEN_REPARSE_POINT
                | FILE_SYNCHRONOUS_IO_NONALERT
                | if directory {
                    FILE_DIRECTORY_FILE
                } else {
                    FILE_NON_DIRECTORY_FILE
                },
            std::ptr::null(),
            0,
        )
    };
    if status < 0 {
        return Err(map_io(nt_error(status)));
    }
    let owned = unsafe { OwnedHandle::from_raw_handle(handle as RawHandle) };
    let mut attributes = FILE_ATTRIBUTE_TAG_INFO {
        FileAttributes: 0,
        ReparseTag: 0,
    };
    if unsafe {
        GetFileInformationByHandleEx(
            handle,
            FileAttributeTagInfo,
            &mut attributes as *mut _ as *mut _,
            size_of::<FILE_ATTRIBUTE_TAG_INFO>() as u32,
        )
    } == 0
    {
        return Err(Error::Io(io::Error::last_os_error().to_string()));
    }
    if attributes.FileAttributes & FILE_ATTRIBUTE_REPARSE_POINT != 0
        || (attributes.FileAttributes & FILE_ATTRIBUTE_DIRECTORY != 0) != directory
        || (!directory && unsafe { GetFileType(handle) } != FILE_TYPE_DISK)
    {
        return Err(Error::InvalidPath);
    }
    if !directory {
        let mut info: BY_HANDLE_FILE_INFORMATION = unsafe { std::mem::zeroed() };
        if unsafe { GetFileInformationByHandle(handle, &mut info) } == 0 {
            return Err(Error::Io(io::Error::last_os_error().to_string()));
        }
        if info.nNumberOfLinks != 1 {
            return Err(Error::InvalidPath);
        }
    }
    Ok((owned, create && iosb.Information == 2))
}

pub(super) struct JournalAccess {
    _ancestors: Vec<OwnedHandle>,
    parent: OwnedHandle,
    journal_name: Vec<u16>,
    lock_name: Vec<u16>,
    acl: OwnerAcl,
}

impl JournalAccess {
    pub(super) fn new(path: &Path) -> Result<Self, Error> {
        let absolute = if path.is_absolute() {
            path.to_path_buf()
        } else {
            std::env::current_dir()
                .map_err(|e| Error::Io(e.to_string()))?
                .join(path)
        };
        let mut components = Vec::new();
        let mut drive = None;
        for component in absolute.components() {
            match component {
                Component::Prefix(prefix) => {
                    let prefix = wide(prefix.as_os_str());
                    if prefix.len() != 2 || prefix[1] != b':' as u16 || drive.is_some() {
                        return Err(Error::InvalidPath);
                    }
                    drive = Some(prefix[0]);
                }
                Component::RootDir => {}
                Component::CurDir => {}
                Component::ParentDir => {
                    if components.pop().is_none() {
                        return Err(Error::InvalidPath);
                    }
                }
                Component::Normal(name) => components.push(safe_component(name)?),
            }
        }
        let drive = drive.ok_or(Error::InvalidPath)?;
        let journal_name = components.pop().ok_or(Error::InvalidPath)?;
        if components.is_empty() {
            // Never apply state-directory policy to a volume root.
            return Err(Error::InvalidPath);
        }
        let mut lock_name = journal_name.clone();
        lock_name.extend(".lock".encode_utf16());
        let acl = OwnerAcl::current()?;
        let volume = [
            b'\\' as u16,
            b'?' as u16,
            b'?' as u16,
            b'\\' as u16,
            drive,
            b':' as u16,
            b'\\' as u16,
        ];
        let mut ancestors = vec![
            open_relative(
                std::ptr::null_mut(),
                &volume,
                true,
                false,
                FILE_READ_ATTRIBUTES | FILE_TRAVERSE | READ_CONTROL | SYNCHRONIZE,
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                std::ptr::null_mut(),
            )?
            .0,
        ];
        acl.validate_directory(ancestors[0].as_raw_handle() as HANDLE)?;
        for (index, component) in components.iter().enumerate() {
            let parent = ancestors
                .last()
                .expect("volume handle retained")
                .as_raw_handle() as HANDLE;
            let final_parent = index + 1 == components.len();
            let next = open_relative(
                parent,
                component,
                true,
                false,
                FILE_READ_ATTRIBUTES
                    | FILE_TRAVERSE
                    | READ_CONTROL
                    | SYNCHRONIZE
                    | if final_parent {
                        FILE_WRITE_ATTRIBUTES | WRITE_DAC
                    } else {
                        0
                    },
                FILE_SHARE_READ | FILE_SHARE_WRITE,
                std::ptr::null_mut(),
            )?
            .0;
            acl.validate_directory(next.as_raw_handle() as HANDLE)?;
            ancestors.push(next);
        }
        let parent = ancestors.pop().ok_or(Error::InvalidPath)?;
        Ok(Self {
            _ancestors: ancestors,
            parent,
            journal_name,
            lock_name,
            acl,
        })
    }

    fn open_name(
        &self,
        name: &[u16],
        create: bool,
        access: u32,
        share: u32,
    ) -> Result<std::fs::File, Error> {
        let (handle, _) = open_relative(
            self.parent.as_raw_handle() as HANDLE,
            name,
            false,
            create,
            access | READ_CONTROL | WRITE_DAC | SYNCHRONIZE,
            share,
            self.acl.descriptor_ptr(),
        )?;
        self.acl.apply(handle.as_raw_handle() as HANDLE)?;
        Ok(unsafe { std::fs::File::from_raw_handle(handle.into_raw_handle()) })
    }

    pub(super) fn open_lock(&self) -> Result<std::fs::File, Error> {
        // Temporarily exclude write handles while enforcing the owner-only
        // DACL on a pre-existing lock file. Other Ozagia writers serialize at
        // this open and then share the stable handle for LockFileEx.
        loop {
            match self.open_name(
                &self.lock_name,
                true,
                FILE_READ_DATA | FILE_WRITE_DATA | FILE_READ_ATTRIBUTES,
                FILE_SHARE_READ,
            ) {
                Ok(file) => {
                    drop(file);
                    break;
                }
                Err(Error::Io(message)) if message.starts_with("win32 error Some(32):") => {
                    std::thread::sleep(std::time::Duration::from_millis(10));
                }
                Err(error) => return Err(error),
            }
        }
        self.open_name(
            &self.lock_name,
            false,
            FILE_READ_DATA | FILE_WRITE_DATA | FILE_READ_ATTRIBUTES,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
        )
    }

    pub(super) fn open_read(&self) -> Result<std::fs::File, Error> {
        self.open_name(
            &self.journal_name,
            false,
            FILE_READ_DATA | FILE_READ_ATTRIBUTES,
            0,
        )
    }

    pub(super) fn open_append(&self) -> Result<std::fs::File, Error> {
        self.open_name(
            &self.journal_name,
            true,
            FILE_APPEND_DATA | FILE_READ_ATTRIBUTES | FILE_WRITE_DATA,
            0,
        )
    }

    pub(super) fn truncate(&self, length: u64) -> Result<(), Error> {
        let file = self.open_name(
            &self.journal_name,
            false,
            FILE_WRITE_DATA | FILE_READ_ATTRIBUTES,
            0,
        )?;
        file.set_len(length).map_err(|e| Error::Io(e.to_string()))?;
        file.sync_all().map_err(|e| Error::Io(e.to_string()))
    }

    pub(super) fn sync_parent(&self) -> Result<(), Error> {
        // Windows does not expose a portable directory-entry flush primitive.
        // FileJournal syncs the journal file before this point; a newly created
        // name's power-loss durability remains explicitly unqualified.
        Ok(())
    }
}
