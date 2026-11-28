use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};
use std::time::{SystemTime, UNIX_EPOCH};

include!(concat!(env!("OUT_DIR"), "/assets.rs"));

const USAGE: &str = "\
host-deep-research — one task in; a report, a source ledger and a receipt out

Usage:
  host-deep-research run --task <task.json> --out <dir> --opencode <path> [--arm null|hffmnnj] [--scratch <dir>] [--keep] [--python <path>]
  host-deep-research verify --pins --opencode <path>
  host-deep-research verify --self-test [--python <path>]
  host-deep-research --version
";

struct Layout {
    root: PathBuf,
}

impl Layout {
    fn extract() -> Result<Self, String> {
        let stamp = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|error| format!("clock: {error}"))?
            .as_nanos();
        let root = env::temp_dir().join(format!("host-deep-research-{}-{stamp}", std::process::id()));
        if root.exists() {
            fs::remove_dir_all(&root).map_err(|error| format!("clear {}: {error}", root.display()))?;
        }
        fs::create_dir_all(&root).map_err(|error| format!("create {}: {error}", root.display()))?;
        for (name, bytes) in ASSETS {
            let path = root.join(name);
            if let Some(parent) = path.parent() {
                fs::create_dir_all(parent)
                    .map_err(|error| format!("create {}: {error}", parent.display()))?;
            }
            fs::write(&path, bytes).map_err(|error| format!("write {}: {error}", path.display()))?;
        }
        Ok(Self { root })
    }

    fn runner(&self) -> PathBuf {
        self.root.join("runner.py")
    }
}

impl Drop for Layout {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
    }
}

fn pin_value(resources: &Path, key: &str) -> Result<String, String> {
    let text = fs::read_to_string(resources.join("pins.json"))
        .map_err(|error| format!("read pins.json: {error}"))?;
    let needle = format!("\"{key}\": \"");
    let start = text
        .find(&needle)
        .ok_or_else(|| format!("pins.json has no {key}"))?
        + needle.len();
    let end = text[start..]
        .find('"')
        .ok_or_else(|| format!("pins.json has an unterminated {key}"))?;
    Ok(text[start..start + end].to_string())
}

fn binary_digest(path: &Path) -> Result<String, String> {
    let output = Command::new("sha256sum")
        .arg(path)
        .output()
        .map_err(|error| format!("run sha256sum: {error}"))?;
    if !output.status.success() {
        return Err(format!("sha256sum exited {}", output.status));
    }
    let text = String::from_utf8_lossy(&output.stdout);
    text.split_whitespace()
        .next()
        .map(str::to_string)
        .ok_or_else(|| "sha256sum printed no digest".to_string())
}

fn check_binary(resources: &Path, opencode: &Path) -> Result<String, String> {
    if !opencode.is_file() {
        return Err(format!(
            "the pinned OpenCode binary is absent at {} (install OpenCode v2.4.2)",
            opencode.display()
        ));
    }
    let expected = pin_value(resources, "binary_sha256")?;
    let actual = binary_digest(opencode)?;
    if actual != expected {
        return Err(format!(
            "the OpenCode binary digest is {actual}, pinned {expected}; install v2.4.2"
        ));
    }
    Ok(actual)
}

fn python_path(args: &[String]) -> String {
    let mut index = 0;
    while index < args.len() {
        if args[index] == "--python" && index + 1 < args.len() {
            return args[index + 1].clone();
        }
        index += 1;
    }
    "python3".to_string()
}

fn run(args: &[String]) -> Result<i32, String> {
    let (mut task, mut out, mut opencode, mut arm, mut scratch, mut keep) = (None, None, None, None, None, false);
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "--task" => {
                task = Some(args.get(index + 1).ok_or("--task needs a value")?.clone());
                index += 2;
            }
            "--out" => {
                out = Some(args.get(index + 1).ok_or("--out needs a value")?.clone());
                index += 2;
            }
            "--opencode" => {
                opencode = Some(args.get(index + 1).ok_or("--opencode needs a value")?.clone());
                index += 2;
            }
            "--arm" => {
                let value = args.get(index + 1).ok_or("--arm needs a value")?.clone();
                if value != "null" && value != "hffmnnj" {
                    return Err(format!("--arm must be null or hffmnnj, not {value}"));
                }
                arm = Some(value);
                index += 2;
            }
            "--scratch" => {
                scratch = Some(args.get(index + 1).ok_or("--scratch needs a value")?.clone());
                index += 2;
            }
            "--keep" => {
                keep = true;
                index += 1;
            }
            "--python" => index += 2,
            other => return Err(format!("unknown run flag {other}")),
        }
    }
    let task = task.ok_or("--task is required")?;
    let out = out.ok_or("--out is required")?;
    let opencode = opencode.ok_or("--opencode is required")?;
    let layout = Layout::extract()?;
    check_binary(&layout.root, Path::new(&opencode))?;
    let mut command = Command::new(python_path(args));
    command
        .arg(layout.runner())
        .arg("--task")
        .arg(task)
        .arg("--out")
        .arg(out)
        .arg("--opencode")
        .arg(opencode);
    if let Some(arm) = arm {
        command.arg("--arm").arg(arm);
    }
    if let Some(scratch) = scratch {
        command.arg("--scratch").arg(scratch);
    }
    if keep {
        command.arg("--keep");
    }
    let status = command.status().map_err(|error| format!("run the runner: {error}"))?;
    Ok(status.code().unwrap_or(1))
}

fn verify(args: &[String]) -> Result<i32, String> {
    let layout = Layout::extract()?;
    if args.iter().any(|arg| arg == "--pins") {
        let opencode = args
            .iter()
            .position(|arg| arg == "--opencode")
            .and_then(|index| args.get(index + 1))
            .ok_or("verify --pins needs --opencode <path>")?;
        let digest = check_binary(&layout.root, Path::new(opencode))?;
        println!("pins: OpenCode v2.4.2 binary {digest} matches");
        println!(
            "pins: model {}/{} deployment {}",
            pin_value(&layout.root, "provider")?,
            pin_value(&layout.root, "route")?,
            pin_value(&layout.root, "deployment_id")?
        );
        return Ok(0);
    }
    if args.iter().any(|arg| arg == "--self-test") {
        let status = Command::new(python_path(args))
            .arg(layout.runner())
            .arg("--self-test")
            .status()
            .map_err(|error| format!("run the self-test: {error}"))?;
        return Ok(status.code().unwrap_or(1));
    }
    Err("verify needs --pins or --self-test".to_string())
}

fn main() -> ExitCode {
    let args: Vec<String> = env::args().skip(1).collect();
    let result = match args.first().map(String::as_str) {
        Some("run") => run(&args[1..]),
        Some("verify") => verify(&args[1..]),
        Some("--version") | Some("version") => {
            println!("host-deep-research {}", env!("CARGO_PKG_VERSION"));
            Ok(0)
        }
        Some("--help") | Some("-h") | Some("help") | None => {
            print!("{USAGE}");
            Ok(0)
        }
        Some(other) => Err(format!("unknown command {other}\n{USAGE}")),
    };
    match result {
        Ok(code) => ExitCode::from(code as u8),
        Err(error) => {
            eprintln!("host-deep-research: {error}");
            ExitCode::from(2)
        }
    }
}
