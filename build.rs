use std::env;
use std::fs;
use std::path::{Path, PathBuf};

fn walk(root: &Path, dir: &Path, files: &mut Vec<PathBuf>) {
    let mut entries: Vec<_> = fs::read_dir(dir)
        .unwrap_or_else(|error| panic!("read {}: {error}", dir.display()))
        .map(|entry| entry.expect("directory entry").path())
        .collect();
    entries.sort();
    for path in entries {
        if path.is_dir() {
            if path.file_name().and_then(|name| name.to_str()) == Some("__pycache__") {
                continue;
            }
            walk(root, &path, files);
        } else if path.is_file() {
            files.push(path.strip_prefix(root).expect("resource under root").to_path_buf());
        }
    }
}

fn main() {
    let manifest = PathBuf::from(env::var("CARGO_MANIFEST_DIR").expect("manifest dir"));
    let resources = manifest.join("resources");
    let mut files = Vec::new();
    walk(&resources, &resources, &mut files);
    files.sort();
    let mut source = String::from("pub static ASSETS: &[(&str, &[u8])] = &[\n");
    for file in &files {
        let name = file.to_string_lossy().replace('\\', "/");
        source.push_str(&format!(
            "    ({name:?}, include_bytes!({:?})),\n",
            resources.join(file).to_string_lossy()
        ));
    }
    source.push_str("];\n");
    let out = PathBuf::from(env::var("OUT_DIR").expect("out dir"));
    fs::write(out.join("assets.rs"), source).expect("write assets.rs");
    println!("cargo:rerun-if-changed=resources");
}
