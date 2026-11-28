use std::process::Command;

#[test]
fn prints_the_version() {
    let output = Command::new(env!("CARGO_BIN_EXE_host-deep-research"))
        .arg("--version")
        .output()
        .expect("run the binary");
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("host-deep-research"));
}

#[test]
fn contract_self_test_passes() {
    let status = Command::new(env!("CARGO_BIN_EXE_host-deep-research"))
        .args(["verify", "--self-test"])
        .status()
        .expect("run the self-test");
    assert!(status.success());
}
