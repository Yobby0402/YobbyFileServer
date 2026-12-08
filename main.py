from yobboy_file_server.main import *  # noqa: F401,F403
from yobboy_file_server.main import __getattr__  # legacy lazy desktop exports
from yobboy_file_server.__main__ import main


if __name__ == '__main__':
    main()
