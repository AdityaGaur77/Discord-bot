"""
Onboarding flow: when a member joins, ask them for their team number and give
them a role named after that number (creating the role if it doesn't exist yet).

The prompt is delivered as a button on the welcome DM. Clicking it opens a modal
so the team number can be validated before a role is created. The button is a
persistent ``DynamicItem`` — it keeps working after the bot restarts, and the
``/setteam`` command is provided as a durable fallback for anyone who misses or
dismisses the DM.
"""

import logging
import re

import discord
from discord import app_commands
from discord.ext import commands

log = logging.getLogger(__name__)


async def assign_team_role(
    guild: discord.Guild,
    member: discord.Member,
    team_number: int,
    *,
    reason: str,
) -> discord.Role:
    """Create (if needed) a role named after the team number and assign it.

    Returns the role. Raises ``discord.Forbidden`` if the bot lacks the
    **Manage Roles** permission, or ``discord.HTTPException`` on other failures.
    """
    role_name = str(team_number)
    role = discord.utils.get(guild.roles, name=role_name)
    if role is None:
        role = await guild.create_role(name=role_name, mentionable=True, reason=reason)
    if role not in member.roles:
        await member.add_roles(role, reason=reason)
    return role


class TeamNumberModal(discord.ui.Modal, title="Enter Your Team Number"):
    """Collects a team number, then creates/assigns the matching role."""

    team_number = discord.ui.TextInput(
        label="Team Number",
        placeholder="e.g. 12345",
        required=True,
        min_length=1,
        max_length=10,
    )

    def __init__(self, bot: commands.Bot, guild_id: int):
        super().__init__()
        self.bot = bot
        self.guild_id = guild_id

    async def on_submit(self, interaction: discord.Interaction):
        raw = self.team_number.value.strip()
        if not raw.isdigit():
            await interaction.response.send_message(
                "❌ Your team number should be digits only (e.g. `12345`). Please try again.",
                ephemeral=True,
            )
            return
        team_number = int(raw)

        # The modal may be submitted from a DM, so resolve the guild/member by id.
        guild = self.bot.get_guild(self.guild_id)
        if guild is None:
            await interaction.response.send_message(
                "❌ I couldn't find that server anymore. Please try again later.",
                ephemeral=True,
            )
            return

        member = guild.get_member(interaction.user.id)
        if member is None:
            try:
                member = await guild.fetch_member(interaction.user.id)
            except discord.NotFound:
                member = None
        if member is None:
            await interaction.response.send_message(
                "❌ You don't appear to be a member of that server anymore.",
                ephemeral=True,
            )
            return

        try:
            role = await assign_team_role(
                guild, member, team_number, reason=f"Team number set by {member}"
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to manage roles in **"
                f"{guild.name}**. Ask an admin to grant me the **Manage Roles** "
                "permission and make sure my role is above the team roles.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            log.exception("Failed to assign team role %s in guild %s", team_number, guild.id)
            await interaction.response.send_message(
                "❌ Something went wrong setting up your role. Please try again in a moment.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"✅ You're all set! You've been given the **{role.name}** role in **{guild.name}**.",
            ephemeral=True,
        )


class TeamNumberButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"onboarding:team_role:(?P<guild_id>\d+)",
):
    """Persistent button that opens the team-number modal.

    The guild id is encoded in the ``custom_id`` so the modal can resolve the
    right server even when the button is clicked from a DM.
    """

    def __init__(self, guild_id: int):
        self.guild_id = guild_id
        super().__init__(
            discord.ui.Button(
                label="Set Team Number",
                style=discord.ButtonStyle.primary,
                emoji="🔢",
                custom_id=f"onboarding:team_role:{guild_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Button,
        match: re.Match[str],
    ):
        return cls(int(match["guild_id"]))

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(
            TeamNumberModal(interaction.client, self.guild_id)
        )


def team_number_view(guild_id: int) -> discord.ui.View:
    """Build a view holding the persistent team-number button for a guild."""
    view = discord.ui.View(timeout=None)
    view.add_item(TeamNumberButton(guild_id))
    return view


class OnboardingCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(
        name="setteam",
        description="Set your team number and get your team role",
    )
    @app_commands.describe(team_number="Your FTC team number")
    async def setteam(self, interaction: discord.Interaction, team_number: int):
        if interaction.guild is None:
            await interaction.response.send_message(
                "❌ Use this command inside a server.", ephemeral=True
            )
            return
        if team_number <= 0:
            await interaction.response.send_message(
                "❌ Team number must be a positive number (e.g. `12345`).", ephemeral=True
            )
            return

        try:
            role = await assign_team_role(
                interaction.guild,
                interaction.user,
                team_number,
                reason=f"Team number set by {interaction.user}",
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ I don't have permission to manage roles here. Ask an admin to "
                "grant me the **Manage Roles** permission and make sure my role is "
                "above the team roles.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            log.exception("Failed to assign team role %s in guild %s", team_number, interaction.guild.id)
            await interaction.response.send_message(
                "❌ Something went wrong setting up your role. Please try again in a moment.",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"✅ You've been given the **{role.name}** role.", ephemeral=True
        )


async def setup(bot: commands.Bot):
    # Register the persistent button so it keeps working across restarts.
    bot.add_dynamic_items(TeamNumberButton)
    await bot.add_cog(OnboardingCog(bot))
