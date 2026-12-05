"""Small frozen entry point: worker children must branch before GUI imports."""
if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == '--maa-control-button':
        from game_hub.maa_current import control_main as main
    elif len(sys.argv) > 1 and sys.argv[1] == '--restore-maa-window':
        from game_hub.tool_windows import restore_main as main
    elif len(sys.argv) > 1 and sys.argv[1] == "--mcp":
        sys.argv.pop(1)
        from game_hub.bridge import main
    else:
        from game_hub.elevation import relaunch_desktop_if_needed
        if relaunch_desktop_if_needed():
            raise SystemExit(0)
        from game_hub.desktop import main

    main()
