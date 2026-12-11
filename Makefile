include $(TOPDIR)/rules.mk

PKG_NAME:=bootsplash
PKG_VERSION:=2.0
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

define Package/bootsplash
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=Python framebuffer boot splash screen
  DEPENDS:=+python3-light
  PKGARCH:=all
endef

define Build/Compile
endef

define Package/bootsplash/install
	$(INSTALL_DIR) $(1)/usr/bin
	$(INSTALL_BIN) ./files/bootsplash.py $(1)/usr/bin/bootsplash.py

	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/bootsplash.init $(1)/etc/init.d/bootsplash
endef

$(eval $(call BuildPackage,bootsplash))
