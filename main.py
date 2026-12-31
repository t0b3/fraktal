import os

from fraktal.Drawing import draw_scenes
from appJar import gui

def create_default_scenes(width: int, height: int) -> dict:

    collection_of_scenes = {}

    scenes = []
    for i in range(47):
        p = {"width": width,
             "height": height,
             "fractal": "mandelbrot",
             "center": -0.8 - 0.1550000000291j,
             "zoomlevel": i,
             "iterate_max": 2560,
             "style": "default"}
        scenes.append(p)
    collection_of_scenes["Mandelbrot"] = scenes

    scenes = []
    for i in range(47):
        p = {"width": width,
             "height": height,
             "fractal": "mandelbrot",
             "center": -0.8 - 0.1550000000291j,
             "zoomlevel": i,
             "iterate_max": 2560,
             "style": "rainbow"}
        scenes.append(p)
    collection_of_scenes["Mandelbrot rainbow"] = scenes

    scenes = []
    for i in range(47):
        p = {"width": width,
             "height": height,
             "fractal": "julia",
             "c": -0.79 + 0.135j,
             "center": +0.4938793215408734 - 0.15j,
             "zoomlevel": i,
             "iterate_max": 2560,
             "style": "default"}
        scenes.append(p)
    collection_of_scenes["Julia"] = scenes

    scenes = []
    for i in range(8):
        p = {"width": width,
             "height": height,
             "fractal": "mandelbrot4",
             "center": +0.4938793215408734 - 0.15j,
             "zoomlevel": i,
             "iterate_max": 2560,
             "style": "default"}
        scenes.append(p)
    collection_of_scenes["Mandelbrot4"] = scenes

    scenes = []
    for i in range(8):
        p = {"width": width,
             "height": height,
             "fractal": "julia4",
             "c": -0.78 + 0.115j,
             "center": +0.4938793215408734 - 0.15j,
             "zoomlevel": i,
             "iterate_max": 2560,
             "style": "default"}
        scenes.append(p)
    collection_of_scenes["Julia4"] = scenes

    return collection_of_scenes


def draw(name: str, scenes: list):
    try:
        draw_scenes(scenes, OUTPUT_PATH=os.path.join("output", name))
        message = "Done, see folder output/" + name
    except Exception as error:
        message = "Error: " + str(error)
    app.queueFunction(app.setLabel, "status", message)
    app.queueFunction(app.enableButton, "Go")


# handle button events
def press(button):
    if button == "Cancel":
        app.stop()
        return

    name = app.getOptionBox("Scenes")
    scenes = create_default_scenes(width=int(app.appWindow.winfo_screenwidth()/2),
                                   height=app.appWindow.winfo_screenheight())
    app.disableButton("Go")
    app.setLabel("status", "Drawing " + str(len(scenes[name])) + " images ...")
    # draw in the background, otherwise the window does not respond
    app.thread(draw, name, scenes[name])


if __name__ == "__main__":
    app = gui("Fractal Designer", "500x600")
    app.addLabel("title", "Fractal Designer")
    app.setLabelBg("title", "grey")
    app.addLabelOptionBox("Scenes", list(create_default_scenes(1, 1)))
    app.addLabel("status", "")
    app.addButtons(["Go", "Cancel"], press)
    # start the GUI
    app.go()
