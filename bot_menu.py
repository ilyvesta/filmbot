"""Public commands in task order; admin commands are never advertised."""
def command_specs(public_game=False):
    return [
        ("start","Home"),
        *([("play_stats","Game stats"),("rank","Game ranking"),("play","Play")] if public_game else []),
        ("discover","Discover"),("mylist","Watchlist"),("donate","Support"),
        ("supporters","Supporters"),("request","Supporter requests"),
        ("donationclaim","My donations"),("survey","Survey"),("help","Help"),
        ("about","About"),("credits","Credits"),
    ]

async def refresh_commands(client,ctx):
    from pyrogram.types import BotCommand
    from chromatic_runtime import game_config
    cfg=await game_config(ctx)
    await client.set_bot_commands([BotCommand(name,label) for name,label in command_specs(cfg["enabled"] and cfg["public"])])
