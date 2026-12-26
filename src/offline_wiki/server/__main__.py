# Worker processes run this file again under another name. They must neither start a server nor spend
# time and memory importing one.
if __name__ == "__main__":
    from .app import main

    main()
