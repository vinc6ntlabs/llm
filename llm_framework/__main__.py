import sys

if sys.argv[1:] == ["stop"]:
    from llm_framework.stop import main
else:
    from llm_framework.app import main

sys.exit(main())
