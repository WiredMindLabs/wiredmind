"""Hand-written deep dive: Voyager. Every fact is from the Wikipedia quotes in data/eng_stories/voyager.json."""
import json
from pathlib import Path

def cam(az, el=12, dist=1.2, target="all"): return {"cam": {"target": target, "dist": dist, "az": az, "el": el}}

B = []
def beat(say, show=None, head=None, cards=None, do=None, chapter=None, end=False):
    b = {"say": say, "show": show or say, "do": do or [], "end": end}
    if head: b["head"] = head
    if cards: b["cards"] = [{"k": k, "v": v, "tone": t} for k, v, t in cards]
    if chapter: b["chapter"] = {"n": chapter[0], "title": chapter[1]}
    B.append(b)

# hook
beat("In 2024, engineers fixed a failing memory chip on Voyager, and every test took 45 hours to answer.",
     head="Fixing <em>Voyager</em>", cards=[("Round trip", "45 hours", "bad")], do=[{"env": "space"}, cam(20, 10, 2.2)])
beat("This is how the Voyager probes are powered, how they talk to Earth, and how engineers keep them working.",
     do=[cam(60, 15, 1.6)])
# 1
beat("Voyager is two identical interstellar probes, Voyager 1 and Voyager 2, each carrying the same systems.", head="The <em>Bad</em> Chip",
     chapter=("Chapter 1", "The Bad Chip"), do=[cam(100, 8, 1.4)])
beat("Inside each one are three different computer types, two of each kind, sometimes used for redundancy.",
     cards=[("Computer types", "three", ""), ("Of each kind", "two", "")], do=[{"explode": 0.35}, cam(140, 14, 1.3)])
beat("Two of each kind means that when one fails, there is another to take over some of the work.", do=[cam(155, 10, 1.3)])
beat("They are custom-built, from CMOS and TTL circuits, mostly from the Texas Instruments 7400 series.",
     cards=[("Chips", "7400 series", "")], do=[cam(170, 20, 1.2)])
beat("You may have read online that Voyager is run by an RCA 1802 microprocessor.", head="A <em>myth</em>", do=[cam(185, 12, 1.2)])
beat("That claim is not supported by the primary design documents. Its guidance computers are custom-built, and identical on both craft.",
     do=[cam(195, 16, 1.3)])
beat("Then one of them developed a fault, and finding it took months of experiments.", do=[{"explode": 0}, cam(200, 10, 1.1)])
beat("Every command and every reply needed a round trip of 45 hours.", cards=[("Round trip", "45 hours", "bad")], do=[cam(230, 6, 1.6)])
beat("The cause was finally traced to one bad memory chip.", head="One bad <em>chip</em>", do=[{"ghost": "slice1"}, cam(250, 18, 1.0)])
beat("The fix was new software, written to work around the bad memory block.", do=[cam(280, 12, 1.1)])
beat("Engineering data came back on 20 April 2024.", cards=[("Data back", "20 April 2024", "ok")], do=[{"ghost": None}, cam(320, 10, 1.5)])
# 2
beat("So where does the power for those computers come from?", head="Nuclear <em>Power</em>",
     chapter=("Chapter 2", "Nuclear Batteries"), do=[cam(0, 20, 1.8)])
beat("Three radioisotope thermoelectric generators, called RTGs.", cards=[("Generators", "three RTGs", "")], do=[{"ghost": "slice0"}, cam(40, 8, 1.1)])
beat("They run on plutonium-238, a different isotope from the plutonium-239 used in nuclear weapons.",
     cards=[("Fuel", "Pu-238", "ok"), ("Not", "Pu-239", "bad")], do=[cam(70, 12, 1.0)])
beat("At launch, they gave about 470 watts at 30 volts.", show="At launch, they gave about 470 W at 30 V.",
     cards=[("Power", "470 W", "ok"), ("Voltage", "30 V", "")], do=[cam(100, 16, 1.2)])
beat("Thermocouples turn the heat from the plutonium into electricity.", do=[cam(130, 10, 1.0)])
beat("But plutonium-238 has a half-life of 87.74 years.", cards=[("Half-life", "87.74 years", "")], do=[{"ghost": None}, cam(160, 14, 1.5)])
beat("So the power output drops by about 0.79 percent every year.", show="So the power output drops by about 0.79% every year.",
     cards=[("Lost per year", "0.79%", "bad")], do=[cam(190, 10, 1.6)])
beat("And the thermocouples wear down too, so the real power falls below even that.", do=[cam(220, 8, 1.7)])
# 3
beat("All long-range talking between Earth and the Voyagers goes through a 3.7 meter high-gain antenna.",
     show="All long-range talking between Earth and the Voyagers goes through a 3.7 m high-gain antenna.",
     head="Calling <em>Home</em>", chapter=("Chapter 3", "Calling Home"), cards=[("Dish", "3.7 m", "")], do=[cam(260, 25, 1.4)])
beat("That is 12 feet across, on a spacecraft built around it.", show="That is 12 ft across, on a spacecraft built around it.",
     cards=[("Diameter", "12 ft", "")], do=[cam(275, 28, 1.3)])
beat("Its beam is narrow: 0.5 degrees wide on X-band, and 2.3 degrees on S-band.",
     show="Its beam is narrow: 0.5° wide on X-band, and 2.3° on S-band.",
     cards=[("X-band", "0.5°", ""), ("S-band", "2.3°", "")], do=[cam(290, 30, 1.2)])
beat("To keep it pointed at Earth, each probe uses a three-axis guidance system, fed by gyroscopes and accelerometers.",
     do=[cam(320, 15, 1.3)])
beat("The same system aims the science instruments at their targets.", do=[cam(350, 10, 1.2)])
beat("Back on Earth, engineers found a way to get a more powerful signal.", do=[cam(20, 5, 2.0)])
beat("Between 1986 and 1989, they combined the signals from several ground dishes into one, like an antenna array.",
     cards=[("Years", "1986 to 1989", "")], do=[cam(50, 12, 1.8)])
beat("This was done at Goldstone in California, Canberra in Australia, and Madrid in Spain.",
     cards=[("Ground dishes", "3 sites", "")] if False else None, do=[cam(80, 18, 1.6)])
# 4
beat("Both Voyagers also carry a message.", head="The Golden <em>Record</em>", chapter=("Chapter 4", "The Golden Record"), do=[cam(110, 10, 1.3)])
beat("A 12-inch golden phonograph record.", show="A 12-inch golden phonograph record.", cards=[("Record", "12 in", "ok")], do=[{"ghost": "slice2"}, cam(140, 20, 1.0)])
beat("It holds pictures and sounds of Earth.", do=[cam(170, 14, 1.1)])
beat("Pictures, sounds, and directions for playing it, all on one disc.", do=[cam(185, 12, 1.1)])
beat("Its cover shows, in symbols, how to play it, along with data on where Earth is.", do=[cam(200, 10, 1.0)])
beat("It is meant as a time capsule, and a message to any civilization, alien or far-future human, that finds a Voyager.",
     do=[{"ghost": None}, cam(230, 8, 2.0)])
# 5
beat("For pictures, each Voyager carries two television-type cameras.", head="Eyes and <em>Memory</em>",
     chapter=("Chapter 5", "Eyes and Memory"), do=[cam(260, 15, 1.3)])
beat("One is wide-angle, with a 200 millimeter lens. The other is narrow-angle, with a 1,500 millimeter lens for more detail.",
     show="One is wide-angle, with a 200 mm lens. The other is narrow-angle, with a 1,500 mm lens for more detail.",
     cards=[("Wide", "200 mm", ""), ("Narrow", "1,500 mm", "ok")], do=[{"explode": 0.3}, cam(290, 12, 1.2)])
beat("The wide camera works at f/3, and the narrow one at f/8.5, in front of their vidicon tubes.",
     show="The wide camera works at f/3, and the narrow one at f/8.5, in front of their vidicon tubes.", do=[cam(305, 14, 1.1)])
beat("Each camera has eight filters on a wheel that can be turned by command.", do=[cam(320, 18, 1.1)])
beat("The smaller instruments and the cameras sit on a movable platform.", do=[{"explode": 0}, cam(350, 22, 1.2)])
beat("That scan platform holds an infrared spectrometer, an ultraviolet spectrometer, the two cameras, and a photopolarimeter.",
     do=[{"ghost": "slice1"}, cam(5, 20, 1.1)])
beat("Pointing the platform aims all of them together.", do=[{"ghost": None}, cam(15, 14, 1.2)])
beat("And data is stored on a single eight-track digital tape recorder.", do=[cam(20, 10, 1.3)])
beat("It records high-rate plasma wave data, which is played back every six months.", do=[cam(50, 8, 1.5)])
beat("A patched memory chip, fading plutonium, a 0.5 degree beam, and a tape recorder. That is how Voyager keeps working.",
     show="A patched memory chip, fading plutonium, a 0.5° beam, and a tape recorder. That is how Voyager keeps working.",
     do=[cam(80, 12, 2.3)])
beat("Which Voyager fix impressed you most? Tell me in the comments, and follow for more engineering stories.", end=True,
     do=[cam(110, 10, 2.0)])

spec = {"title": "How Engineers Keep Voyager Working",
        "description": "A computer fault fixed with a 45-hour round trip, nuclear batteries, a 3.7 m dish and a golden record.\nThe engineering that keeps the Voyager probes going.",
        "hashtags": ["voyager", "nasa", "space", "engineering", "spacecraft", "science"], "beats": B}
Path(__file__).with_name("voyager-long.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False), encoding="utf-8")
print(len(B), "beats,", sum(len(b["say"].split()) for b in B), "words")
