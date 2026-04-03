import homeauto
from homeauto.models import (
    db,
    Interface,
    Device,
    Category,
    Role,
    User,
    AccessLevel,
)
from homeauto.models.message import MessageTemplate, Message


def test_model_imports_and_relationships():
    with homeauto.app.app_context():
        db.drop_all()
        db.create_all()

        role = Role(name="admin")
        user = User(username="alice", password_hash="x", role=role)
        iface = Interface(name="if1", type="GPIO")
        device = Device(interface_name="if1", pin=1, name="d1", type="relay")
        cat = Category(name="c1")
        device.categories.append(cat)
        level = AccessLevel(name="lvl1", devices=[device])
        tmpl = MessageTemplate(name="tmpl", slides=[])
        msg = Message(slug="m1", template=tmpl, owner=user)

        db.session.add_all([role, user, iface, device, cat, level, tmpl, msg])
        db.session.commit()

        assert device.categories[0] == cat
        assert level.devices[0] == device
        assert msg.owner == user
        assert msg.endpoint_path.endswith("/messages/reels/m1")
        assert msg.assignment() is None
