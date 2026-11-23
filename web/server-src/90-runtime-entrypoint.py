def _configure_runtime_diagnostics(state_root: Path) -> None:
    """Capture server crashes, uncaught worker exceptions and termination signals."""
    global RUNTIME_FAULT_STREAM, THREAD_DUMP_SIGNAL_READY
    THREAD_DUMP_SIGNAL_READY = False
    log_dir = state_root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_root, 0o700); os.chmod(log_dir, 0o700)
    runtime_log = log_dir / "dashboard-runtime.log"
    handler = logging.FileHandler(runtime_log, encoding="utf-8")
    os.chmod(runtime_log, 0o600)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(threadName)s %(message)s",
        handlers=[handler, logging.StreamHandler(sys.stderr)],
        force=True,
    )
    def uncaught(exc_type, exc_value, exc_traceback):
        logging.critical("Uncaught main-thread exception", exc_info=(exc_type, exc_value, exc_traceback))
    sys.excepthook = uncaught
    if hasattr(threading, "excepthook"):
        def thread_uncaught(args):
            logging.error("Uncaught exception in thread %s", args.thread.name if args.thread else "unknown",
                          exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
        threading.excepthook = thread_uncaught
    fault_log = log_dir / "dashboard-faults.log"
    RUNTIME_FAULT_STREAM = fault_log.open("ab", buffering=0)
    os.chmod(fault_log, 0o600)
    faulthandler.enable(file=RUNTIME_FAULT_STREAM, all_threads=True)
    if hasattr(signal, "SIGUSR1"):
        try:
            faulthandler.register(signal.SIGUSR1, file=RUNTIME_FAULT_STREAM,
                                  all_threads=True, chain=False)
            THREAD_DUMP_SIGNAL_READY = True
            logging.info("Thread-stack snapshots are enabled on SIGUSR1.")
        except (OSError, RuntimeError, ValueError) as exc:
            logging.warning("Could not enable on-demand thread-stack snapshots: %s", type(exc).__name__)
    for signum in (signal.SIGTERM, signal.SIGINT):
        def log_termination(received_signal, _frame):
            logging.warning("DevConsole server received signal %s; shutting down.", received_signal)
            raise SystemExit(128 + received_signal)
        signal.signal(signum, log_termination)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cli",required=True); parser.add_argument("--config-root",required=True)
    parser.add_argument("--state-root",required=True); parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--port",type=int,default=8765); args=parser.parse_args()
    if args.host not in ("127.0.0.1","::1"): raise SystemExit("Refusing to bind the dashboard to a non-loopback address.")
    if not Path(args.cli).is_file() or not os.access(args.cli,os.X_OK):
        raise SystemExit("DevConsole CLI was not found or is not executable. Run install.sh again.")
    server=DevConsoleServer((args.host,args.port),Handler)
    server.cli_path=args.cli; server.config_root=Path(args.config_root); server.state_root=Path(args.state_root)
    server.started_at=time.time()
    _configure_runtime_diagnostics(server.state_root)
    _restore_job_index(server.state_root)
    logging.info("DevConsole Studio starting: pid=%s port=%s python=%s", os.getpid(), args.port, sys.version.split()[0])
    print(f"DevConsole Studio listening on http://127.0.0.1:{args.port}",flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        logging.warning("DevConsole server stopped by keyboard interrupt.")
    finally:
        server.server_close()
        logging.info("DevConsole Studio stopped: pid=%s", os.getpid())

if __name__=="__main__": main()
