"""Controller posts. Each consumes resolved moves and never replans."""

from convmill.posts.linuxcnc import LinuxCNCPost

POSTS = {"linuxcnc": LinuxCNCPost}


def get_post(post_id: str):
    cls = POSTS.get(post_id)
    return cls() if cls else None
