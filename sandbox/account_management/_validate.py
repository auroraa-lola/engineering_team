import gradio as gr

from app import create_app


def main():
    demo = create_app()
    assert isinstance(demo, gr.Blocks)
    print("create_app() constructed successfully as gr.Blocks")


if __name__ == "__main__":
    main()
