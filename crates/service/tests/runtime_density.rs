//! Bootstrap isolated data using the same registry as p28_lazy_runtime.
#![cfg(all(target_os = "linux", feature = "test-support"))]

use open_compute_core::SystemClock;
use open_compute_service::config_load::load_platform_config;
use open_compute_service::instance_registry::{InstanceRegistry, ServiceScope};
use open_compute_storage::PlatformStorage;
use std::path::PathBuf;
use std::time::SystemTime;

#[test]
#[ignore = "called by test/stress/runtime_density.py on disposable Linux hosts"]
fn register_density_instance() {
    let root = PathBuf::from(std::env::var_os("DENSITY_ROOT").expect("DENSITY_ROOT"));
    let loaded = load_platform_config(&root.join("compute.toml")).unwrap();
    let storage = PlatformStorage::bootstrap(&loaded.config.data, &SystemClock).unwrap();
    let id = storage.identity().instance_id.to_string();
    drop(storage);
    InstanceRegistry::with_roots(root.join("system"), root.join("user"))
        .register(&loaded.path, ServiceScope::User, SystemTime::now())
        .unwrap();
    std::fs::write(root.join("id"), id).unwrap();
}
