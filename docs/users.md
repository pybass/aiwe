# Users

How users and access behave in aiwe, in detail: the admin, the passwords, and who may see and change a
project. How agents work is in [agents-work.md](agents-work.md).

## Users and the admin

- While the app has no users, it asks to create the first one. That user is the admin, and the only
  one: nobody else becomes an admin, and the admin cannot be deleted.
- The admin creates the other users and deletes them. The admin also adds the agents.
- The admin says which users may create projects. A user who may not works only in the projects other
  users open to them, such as a login for a shared tablet.
- A deleted user leaves their messages in the chats. A user who alone has full access to a project
  cannot be deleted: nobody could open that project to anyone after.

## Passwords

- A user changes their own password, with the current one. The admin sets the password of any user
  without it.
- A new password ends every session of the user.
- A sign-in holds for 30 days. After 5 wrong passwords in a row a username waits a minute, the right
  password included.

## Access to a project

- A project is open only to the users on its access list, each at one of two levels: to read it, or
  with full access.
- A user who creates a project gets full access to it.
- A user who reads sees the chats and the files, and changes nothing. A user with full access also
  creates chats, writes to agents, stops them, sets their models, uses the trash, and changes the
  access list.
- A user with full access opens the project to other users, at either level, and takes it back. Nobody
  changes their own level, so a project always keeps a user with full access.
- The admin has no access of their own: a project is open to the admin only when its list names them.
- To a user it is not open to, a project answers as if it did not exist.
- Every user may write to every agent, in any project where they have full access.
